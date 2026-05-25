"""
recovery/fallback_chain.py — Ordered fallback chains for data retrieval.

``FallbackChain`` tries each callable in turn and returns the first success.
If every option fails it raises ``FallbackExhaustedError``.

Pre-built chains
----------------
price_data_chain(ticker)    — daily OHLCV DataFrame (yfinance → stooq)
current_price_chain(ticker) — float current price   (yfinance → stooq)
"""

import functools
import logging
from datetime import datetime, timezone
from typing import Any, Callable

from core.database import get_db

logger = logging.getLogger(__name__)


# ------------------------------------------------------------------ #
# Exceptions
# ------------------------------------------------------------------ #


class FallbackExhaustedError(Exception):
    """Raised when every option in a FallbackChain has failed."""

    def __init__(self, errors: list[tuple[str, str]]) -> None:
        detail = "; ".join(f"{name}: {err}" for name, err in errors)
        super().__init__(f"All fallbacks exhausted — {detail}")
        self.errors = errors


# ------------------------------------------------------------------ #
# FallbackChain
# ------------------------------------------------------------------ #


class FallbackChain:
    """Try each callable in *chain* in order; return the first success.

    Parameters
    ----------
    chain: Ordered list of callables to try.
           Each callable must accept the same ``(*args, **kwargs)``
           signature as the others in the chain.
    """

    def __init__(self, chain: list[Callable]) -> None:
        if not chain:
            raise ValueError("FallbackChain requires at least one callable")
        self._chain = chain

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def execute(self, *args: Any, **kwargs: Any) -> Any:
        """Try each function in order; return the first successful result.

        Every attempt is recorded in the ``recovery`` table.

        Raises
        ------
        FallbackExhaustedError: if every function raises an exception.
        """
        errors: list[tuple[str, str]] = []

        for idx, func in enumerate(self._chain):
            func_name = getattr(func, "__name__", None) or repr(func)
            # Support functools.partial — extract the wrapped function name
            if isinstance(func, functools.partial):
                func_name = getattr(func.func, "__name__", repr(func.func))

            logger.debug(
                "FallbackChain: trying option %d/%d — %s",
                idx + 1, len(self._chain), func_name,
            )

            try:
                result = func(*args, **kwargs)

                self._log_attempt(
                    component=func_name,
                    succeeded=True,
                    error="",
                    strategy="fallback",
                )
                logger.info(
                    "FallbackChain: option %d (%s) succeeded", idx + 1, func_name
                )
                return result

            except Exception as exc:
                err_msg = str(exc)
                errors.append((func_name, err_msg))
                self._log_attempt(
                    component=func_name,
                    succeeded=False,
                    error=err_msg,
                    strategy="fallback",
                )
                logger.warning(
                    "FallbackChain: option %d (%s) failed: %s",
                    idx + 1, func_name, exc,
                )

        raise FallbackExhaustedError(errors)

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _log_attempt(
        self,
        component: str,
        succeeded: bool,
        error: str,
        strategy: str,
    ) -> None:
        """Persist a recovery attempt to the ``recovery`` table."""
        try:
            conn = get_db()
            conn.execute(
                """
                INSERT INTO recovery (component, error, strategy_used, succeeded)
                VALUES (?, ?, ?, ?)
                """,
                (component, error, strategy, int(succeeded)),
            )
            conn.commit()
        except Exception as db_exc:
            # Never let a DB failure obscure the real error
            logger.error("FallbackChain: could not write recovery log: %s", db_exc)


# ------------------------------------------------------------------ #
# Pre-built chains
# ------------------------------------------------------------------ #


def price_data_chain(ticker: str):
    """Return daily OHLCV data for *ticker*, trying yfinance then stooq.

    Returns
    -------
    pandas.DataFrame with at least Open/High/Low/Close/Volume columns.
    """
    from providers import yfinance_provider, stooq_provider  # local import to avoid circular deps

    chain = FallbackChain(
        chain=[
            functools.partial(yfinance_provider.get_daily_data, ticker),
            functools.partial(stooq_provider.get_daily_data, ticker),
        ]
    )
    logger.debug("price_data_chain for %s", ticker)
    return chain.execute()


def current_price_chain(ticker: str) -> float:
    """Return the current price for *ticker*, trying yfinance then stooq.

    Returns
    -------
    float — latest traded price.
    """
    from providers import yfinance_provider, stooq_provider  # local import to avoid circular deps

    chain = FallbackChain(
        chain=[
            functools.partial(yfinance_provider.get_current_price, ticker),
            functools.partial(stooq_provider.get_current_price, ticker),
        ]
    )
    logger.debug("current_price_chain for %s", ticker)
    return chain.execute()
