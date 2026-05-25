"""
providers/fred_provider.py — Macro indicators: VIX and interest rates.
VIX is fetched via yfinance (^VIX) as primary source.
Rate series (DFF, T10Y2Y) are fetched from FRED if FRED_API_KEY is set.
"""

import logging
import os
from datetime import datetime, timezone
from typing import Optional

import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)

_FRED_API_KEY = os.environ.get("FRED_API_KEY", "")
_FRED_BASE = "https://api.stlouisfed.org/fred/series/observations"

_VIX_SHOCK_LEVEL = 25.0
_VIX_JUMP_PCT = 0.20  # 20 % intraday jump


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _fetch_fred_series(series_id: str, days: int = 5) -> pd.Series:
    """Fetch a FRED series via the public REST API.

    Returns a pandas Series indexed by date (UTC), or empty Series on error.
    """
    if not _FRED_API_KEY:
        logger.debug("FRED_API_KEY not set; skipping series %s", series_id)
        return pd.Series(dtype=float)

    import requests  # local import to avoid hard failure if requests not installed

    try:
        resp = requests.get(
            _FRED_BASE,
            params={
                "series_id": series_id,
                "api_key": _FRED_API_KEY,
                "file_type": "json",
                "limit": days + 5,
                "sort_order": "desc",
            },
            timeout=10,
        )
        resp.raise_for_status()
        obs = resp.json().get("observations", [])
    except Exception as exc:
        logger.warning("FRED fetch failed for %s: %s", series_id, exc)
        return pd.Series(dtype=float)

    records = {}
    for o in obs:
        if o.get("value") == ".":
            continue
        try:
            dt = pd.Timestamp(o["date"], tz="UTC")
            records[dt] = float(o["value"])
        except (KeyError, ValueError):
            continue

    s = pd.Series(records, dtype=float).sort_index()
    return s.tail(days)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def get_vix(days: int = 5) -> pd.DataFrame:
    """Return recent VIX daily data as a DataFrame with a 'Close' column.

    Uses ^VIX from yfinance as primary source.
    Falls back to an empty DataFrame if yfinance is unavailable.
    """
    import yfinance as yf  # local import — graceful failure

    logger.debug("get_vix(days=%d)", days)
    try:
        period_map = {5: "5d", 10: "10d", 20: "1mo", 60: "3mo"}
        period = period_map.get(days, f"{days}d")
        df = yf.download("^VIX", period=period, interval="1d", progress=False, auto_adjust=True)
        if df.empty:
            raise ValueError("Empty VIX data from yfinance")
        if isinstance(df.columns, pd.MultiIndex):
            df.columns = df.columns.get_level_values(0)
        df.index = pd.to_datetime(df.index, utc=True)
        df = df.tail(days)
        logger.debug("VIX data: %d rows, last close=%.2f", len(df), float(df["Close"].iloc[-1]))
        return df
    except Exception as exc:
        logger.warning("get_vix failed: %s", exc)
        return pd.DataFrame()


def detect_macro_shock() -> Optional[dict]:
    """Detect a macro VIX shock.

    Triggers when VIX > 25 OR VIX jumped >= 20 % in the most recent single day.

    Returns a signal dict or None.
    """
    logger.debug("detect_macro_shock()")
    try:
        df = get_vix(days=5)
        if df.empty or "Close" not in df.columns:
            return None

        closes = df["Close"].dropna()
        if len(closes) < 1:
            return None

        current_vix = float(closes.iloc[-1])
        shock_reason = None

        if current_vix > _VIX_SHOCK_LEVEL:
            shock_reason = f"VIX={current_vix:.2f} exceeds threshold {_VIX_SHOCK_LEVEL}"

        if len(closes) >= 2:
            prev_vix = float(closes.iloc[-2])
            if prev_vix > 0:
                jump_pct = (current_vix - prev_vix) / prev_vix
                if abs(jump_pct) >= _VIX_JUMP_PCT:
                    shock_reason = (
                        f"VIX jumped {jump_pct * 100:.1f}% "
                        f"({prev_vix:.2f} -> {current_vix:.2f})"
                    )

        if shock_reason:
            signal = {
                "signal_type": "macro_shock",
                "value": current_vix,
                "magnitude": current_vix,
                "threshold": _VIX_SHOCK_LEVEL,
                "reason": shock_reason,
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }
            logger.info("Macro shock detected: %s", shock_reason)
            return signal

    except Exception as exc:
        logger.warning("detect_macro_shock failed: %s", exc)

    return None


def get_rates() -> dict:
    """Return current interest rate indicators.

    Fetches DFF (Fed Funds Rate) and T10Y2Y (10Y-2Y spread) from FRED if
    FRED_API_KEY is set in the environment; otherwise returns an empty dict.

    Return dict keys: DFF (float), T10Y2Y (float), fetched_at (ISO str).
    """
    result: dict = {}

    if not _FRED_API_KEY:
        logger.debug("FRED_API_KEY not configured; get_rates returning empty dict")
        return result

    for series_id in ("DFF", "T10Y2Y"):
        s = _fetch_fred_series(series_id, days=5)
        if not s.empty:
            result[series_id] = float(s.iloc[-1])
        else:
            logger.debug("No data for FRED series %s", series_id)

    result["fetched_at"] = datetime.now(timezone.utc).isoformat()
    logger.debug("get_rates result: %s", result)
    return result
