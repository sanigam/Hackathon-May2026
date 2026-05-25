"""
recovery/controller.py — High-level recovery orchestrator.

RecoveryController decides which strategy to apply when a component
reports an error and tracks every attempt in the ``recovery`` DB table
and the event bus.

Strategies
----------
retry_with_backoff   — 3 attempts with exponential delays (2s, 4s, 8s)
circuit_break        — delegate to the named CircuitBreaker
escalate             — log a critical event and stop retrying
"""

import logging
import time
from typing import Any, Callable, Optional

from core.database import get_db
from core.event_bus import bus
from recovery.circuit_breaker import get_breaker, CircuitBreakerOpenError

logger = logging.getLogger(__name__)

# Components that should be circuit-broken rather than plain-retried
_CIRCUIT_BREAK_COMPONENTS = {
    "yfinance_provider",
    "stooq_provider",
    "sec_edgar_provider",
    "fred_provider",
    "rss_provider",
    "notion_mcp",
    "slack_mcp",
    "github_mcp",
}

# Components where we escalate immediately (no retries)
_ESCALATE_IMMEDIATELY = {
    "database",
    "audit_log",
}


class RecoveryController:
    """Centralised error-handling and recovery coordinator.

    Usage
    -----
    controller = RecoveryController()
    result = controller.handle_failure(
        component="yfinance_provider",
        error=exc,
        context={"func": some_callable, "args": (ticker,), "kwargs": {}},
    )
    """

    def __init__(self) -> None:
        logger.info("RecoveryController initialised")

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def handle_failure(
        self, component: str, error: Exception, context: dict
    ) -> dict:
        """Determine and execute a recovery strategy.

        Parameters
        ----------
        component: Name of the failing component (matches _CIRCUIT_BREAK_COMPONENTS
                   or _ESCALATE_IMMEDIATELY for special handling).
        error:     The exception that was raised.
        context:   Must contain ``func`` (callable) and optionally ``args``
                   (tuple) and ``kwargs`` (dict) to retry/circuit-break with.

        Returns
        -------
        dict with keys:
            strategy_used, succeeded, fallback_used, escalated,
            result (present on success), error (present on failure)
        """
        func: Optional[Callable] = context.get("func")
        args: tuple = context.get("args", ())
        kwargs: dict = context.get("kwargs", {})

        self.log_recovery_event(
            f"[{component}] failure detected: {type(error).__name__}: {error}"
        )

        outcome = {
            "strategy_used": None,
            "succeeded": False,
            "fallback_used": False,
            "escalated": False,
            "result": None,
            "error": str(error),
        }

        # --- Escalate immediately for critical infrastructure ---
        if component in _ESCALATE_IMMEDIATELY:
            logger.critical(
                "RecoveryController: ESCALATE immediately for '%s' — %s",
                component, error,
            )
            outcome["strategy_used"] = "escalate"
            outcome["escalated"] = True
            self._persist_recovery(component, str(error), "escalate", False)
            bus.publish(
                "recovery_event",
                {
                    "component": component,
                    "strategy": "escalate",
                    "succeeded": False,
                    "error": str(error),
                },
            )
            return outcome

        # --- Circuit-break for known flaky external providers ---
        if component in _CIRCUIT_BREAK_COMPONENTS and func is not None:
            outcome["strategy_used"] = "circuit_break"
            try:
                breaker = get_breaker(component)
                result = breaker.call(func, *args, **kwargs)
                outcome["succeeded"] = True
                outcome["result"] = result
                self._persist_recovery(component, str(error), "circuit_break", True)
                self.log_recovery_event(
                    f"[{component}] circuit_break probe succeeded"
                )
                return outcome
            except CircuitBreakerOpenError as cbe:
                logger.warning(
                    "RecoveryController: circuit open for '%s' — %s", component, cbe
                )
                outcome["error"] = str(cbe)
                self._persist_recovery(component, str(cbe), "circuit_break", False)
                outcome["escalated"] = True
                return outcome
            except Exception as retry_exc:
                logger.error(
                    "RecoveryController: circuit_break attempt failed for '%s': %s",
                    component, retry_exc,
                )
                outcome["error"] = str(retry_exc)
                # Fall through to retry
                outcome["strategy_used"] = "retry_with_backoff"

        # --- Default: retry with exponential backoff ---
        if func is not None:
            outcome["strategy_used"] = "retry_with_backoff"
            try:
                result = self.retry_with_backoff(func, *args, **kwargs)
                outcome["succeeded"] = True
                outcome["result"] = result
                self._persist_recovery(component, str(error), "retry_with_backoff", True)
                self.log_recovery_event(
                    f"[{component}] retry_with_backoff succeeded"
                )
            except Exception as retry_exc:
                logger.error(
                    "RecoveryController: all retries exhausted for '%s': %s",
                    component, retry_exc,
                )
                outcome["error"] = str(retry_exc)
                outcome["escalated"] = True
                self._persist_recovery(
                    component, str(retry_exc), "retry_with_backoff", False
                )
                self.log_recovery_event(
                    f"[{component}] retry_with_backoff FAILED — escalating"
                )
        else:
            # No callable provided — can only log and escalate
            outcome["strategy_used"] = "escalate"
            outcome["escalated"] = True
            self._persist_recovery(component, str(error), "escalate", False)
            self.log_recovery_event(
                f"[{component}] no callable in context — escalating"
            )

        bus.publish(
            "recovery_event",
            {
                "component": component,
                "strategy": outcome["strategy_used"],
                "succeeded": outcome["succeeded"],
                "escalated": outcome["escalated"],
                "error": outcome["error"],
            },
        )
        return outcome

    def retry_with_backoff(
        self,
        func: Callable,
        *args: Any,
        max_retries: int = 3,
        initial_delay: float = 2.0,
        **kwargs: Any,
    ) -> Any:
        """Call *func* up to *max_retries* times with exponential delays.

        Delays: initial_delay, initial_delay×2, initial_delay×4, …

        Raises
        ------
        The last exception raised by *func* if all attempts fail.
        """
        delay = initial_delay
        last_exc: Optional[Exception] = None

        for attempt in range(1, max_retries + 1):
            try:
                result = func(*args, **kwargs)
                if attempt > 1:
                    logger.info(
                        "retry_with_backoff: succeeded on attempt %d/%d",
                        attempt, max_retries,
                    )
                return result
            except Exception as exc:
                last_exc = exc
                if attempt < max_retries:
                    logger.warning(
                        "retry_with_backoff: attempt %d/%d failed (%s) — "
                        "sleeping %.1fs before retry",
                        attempt, max_retries, exc, delay,
                    )
                    time.sleep(delay)
                    delay *= 2
                else:
                    logger.error(
                        "retry_with_backoff: attempt %d/%d failed (%s) — "
                        "no more retries",
                        attempt, max_retries, exc,
                    )

        raise last_exc  # type: ignore[misc]  # always set after the loop

    def log_recovery_event(self, message: str) -> None:
        """Log a recovery message to both Python logging and the event bus."""
        logger.info("RecoveryController: %s", message)
        bus.publish("recovery_event", {"message": message})

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    def _persist_recovery(
        self,
        component: str,
        error: str,
        strategy: str,
        succeeded: bool,
    ) -> None:
        """Write a row to the ``recovery`` table."""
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
            logger.error(
                "RecoveryController: could not persist recovery row: %s", db_exc
            )
