"""
providers/stooq_provider.py — Market data via Stooq (pandas-datareader).
Fallback provider used when yfinance is unavailable or rate-limited.
"""

import logging
from datetime import datetime, timedelta, timezone
from typing import Optional

import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)


def _stooq_ticker(ticker: str) -> str:
    """Convert a plain US ticker to Stooq format (append .US if no suffix)."""
    if "." in ticker:
        return ticker
    return f"{ticker}.US"


def get_daily_data(ticker: str, days: int = 30) -> pd.DataFrame:
    """Fetch daily OHLCV data for *ticker* from Stooq via pandas_datareader.

    Returns a DataFrame indexed by date with columns Open, High, Low, Close, Volume.
    Raises RuntimeError if the fetch fails.
    """
    from pandas_datareader import data as pdr

    end = datetime.now(tz=timezone.utc)
    # Add a buffer so weekends / holidays don't leave us short
    start = end - timedelta(days=days + 10)

    stooq_sym = _stooq_ticker(ticker)
    logger.debug("stooq get_daily_data(%s -> %s, days=%d)", ticker, stooq_sym, days)

    try:
        df = pdr.DataReader(stooq_sym, "stooq", start=start, end=end)
    except Exception as exc:
        raise RuntimeError(f"Stooq fetch failed for {ticker}: {exc}") from exc

    if df.empty:
        raise RuntimeError(f"Stooq returned empty data for {ticker}")

    # Stooq returns newest-first; sort ascending
    df = df.sort_index()
    # Trim to requested number of trading days
    df = df.tail(days)
    df.index = pd.to_datetime(df.index, utc=True)

    # Normalise column names
    df.columns = [c.strip().capitalize() for c in df.columns]
    logger.debug("stooq returned %d rows for %s", len(df), ticker)
    return df


def get_current_price(ticker: str) -> float:
    """Return the most recent closing price for *ticker* from Stooq.

    Fetches 5 days of daily data and returns the last available close.
    """
    df = get_daily_data(ticker, days=5)
    close_col = next(
        (c for c in df.columns if c.lower() == "close"), None
    )
    if close_col is None:
        raise RuntimeError(f"No Close column in Stooq data for {ticker}: {df.columns.tolist()}")

    price = float(df[close_col].dropna().iloc[-1])
    logger.debug("stooq current_price(%s) = %.4f", ticker, price)
    return price


def detect_premarket_gap(ticker: str, threshold: float = 0.02) -> Optional[dict]:
    """Detect a pre-market gap by comparing the last two daily closes from Stooq.

    A gap is detected when |close_today - close_prev| / close_prev >= threshold.

    Note: Stooq provides end-of-day data only, so this approximates a gap by
    comparing the two most recent closes.  For true pre-market detection pair
    this with an intraday provider.

    Returns a signal dict or None.
    """
    logger.debug("detect_premarket_gap(%s, threshold=%.3f)", ticker, threshold)
    try:
        df = get_daily_data(ticker, days=10)
        close_col = next(
            (c for c in df.columns if c.lower() == "close"), None
        )
        if close_col is None or len(df) < 2:
            return None

        closes = df[close_col].dropna()
        if len(closes) < 2:
            return None

        prev_close = float(closes.iloc[-2])
        last_close = float(closes.iloc[-1])

        if prev_close <= 0:
            return None

        gap_pct = (last_close - prev_close) / prev_close
        if abs(gap_pct) >= threshold:
            signal = {
                "ticker": ticker,
                "signal_type": "premarket_gap",
                "value": gap_pct,
                "magnitude": abs(gap_pct),
                "threshold": threshold,
                "prev_close": prev_close,
                "last_close": last_close,
                "timestamp": closes.index[-1].isoformat(),
            }
            logger.info(
                "Pre-market gap detected for %s: %.2f%%", ticker, gap_pct * 100
            )
            return signal

    except Exception as exc:
        logger.warning("detect_premarket_gap failed for %s: %s", ticker, exc)

    return None
