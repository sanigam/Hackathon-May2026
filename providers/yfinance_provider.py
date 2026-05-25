"""
providers/yfinance_provider.py — Market data via yfinance.
Primary provider for price bars, daily history, baselines, and spike/surge detection.
Includes retry logic with exponential backoff for rate limit resilience.
"""

import logging
import time
from typing import Optional

import numpy as np
import pandas as pd
import yfinance as yf

logger = logging.getLogger(__name__)

_MAX_RETRIES = 3
_BACKOFF_BASE = 2.0  # seconds


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _retry(fn, *args, **kwargs):
    """Call fn(*args, **kwargs) up to _MAX_RETRIES times with exponential backoff."""
    last_exc: Optional[Exception] = None
    for attempt in range(_MAX_RETRIES):
        try:
            return fn(*args, **kwargs)
        except Exception as exc:
            last_exc = exc
            wait = _BACKOFF_BASE ** attempt
            logger.warning(
                "yfinance call failed (attempt %d/%d): %s — retrying in %.1fs",
                attempt + 1,
                _MAX_RETRIES,
                exc,
                wait,
            )
            time.sleep(wait)
    raise RuntimeError(
        f"yfinance: all {_MAX_RETRIES} attempts failed for args={args} kwargs={kwargs}"
    ) from last_exc


def _download(ticker: str, period: str, interval: str) -> pd.DataFrame:
    df = yf.download(
        ticker,
        period=period,
        interval=interval,
        auto_adjust=True,
        progress=False,
        threads=False,
    )
    if df.empty:
        raise ValueError(f"No data returned for {ticker} period={period} interval={interval}")
    # Flatten multi-level columns produced by yfinance >= 0.2
    if isinstance(df.columns, pd.MultiIndex):
        df.columns = df.columns.get_level_values(0)
    return df


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def get_price_bars(ticker: str, period: str = "1d", interval: str = "1m") -> pd.DataFrame:
    """Return OHLCV bars for *ticker* over *period* at *interval* resolution.

    Returns a DataFrame indexed by datetime with columns:
    Open, High, Low, Close, Volume.
    """
    logger.debug("get_price_bars(%s, period=%s, interval=%s)", ticker, period, interval)
    df = _retry(_download, ticker, period, interval)
    df.index = pd.to_datetime(df.index, utc=True)
    return df


def get_current_price(ticker: str) -> float:
    """Return the most recent trade price for *ticker*."""
    logger.debug("get_current_price(%s)", ticker)

    def _fetch():
        t = yf.Ticker(ticker)
        info = t.fast_info
        price = getattr(info, "last_price", None)
        if price is None or np.isnan(price):
            # Fallback: last 1-day close from 1m bars
            df = _download(ticker, period="1d", interval="1m")
            price = float(df["Close"].iloc[-1])
        return float(price)

    return _retry(_fetch)


def get_daily_data(ticker: str, period: str = "30d") -> pd.DataFrame:
    """Return daily OHLCV bars for *ticker* over *period*.

    Returns a DataFrame indexed by date.
    """
    logger.debug("get_daily_data(%s, period=%s)", ticker, period)
    df = _retry(_download, ticker, period, "1d")
    df.index = pd.to_datetime(df.index, utc=True)
    return df


def compute_baseline(ticker: str) -> dict:
    """Compute rolling baseline statistics for *ticker* from the last 30 days.

    Returns a dict with keys:
        avg_return   – mean daily log-return
        avg_volume   – mean daily volume
        volatility   – std of daily log-returns (annualised)
        last_close   – most recent closing price
    """
    logger.debug("compute_baseline(%s)", ticker)
    df = get_daily_data(ticker, period="30d")
    closes = df["Close"].dropna()
    volumes = df["Volume"].dropna()

    log_returns = np.log(closes / closes.shift(1)).dropna()

    baseline = {
        "avg_return": float(log_returns.mean()),
        "avg_volume": float(volumes.mean()),
        "volatility": float(log_returns.std() * np.sqrt(252)),
        "last_close": float(closes.iloc[-1]),
    }
    logger.debug("baseline for %s: %s", ticker, baseline)
    return baseline


def detect_price_spike(ticker: str, threshold: float = 3.0) -> Optional[dict]:
    """Detect an intraday price spike vs the 30-day daily baseline.

    A spike is defined as: abs(intraday_move) > threshold * daily_volatility.

    Returns a signal dict or None if no spike detected.
    Signal dict keys: ticker, signal_type, value, magnitude, threshold, timestamp.
    """
    logger.debug("detect_price_spike(%s, threshold=%.2f)", ticker, threshold)
    try:
        baseline = compute_baseline(ticker)
        bars = get_price_bars(ticker, period="1d", interval="1m")
        if bars.empty or len(bars) < 2:
            return None

        open_price = float(bars["Open"].iloc[0])
        current_price = float(bars["Close"].iloc[-1])
        if open_price <= 0:
            return None

        intraday_return = (current_price - open_price) / open_price
        daily_vol = baseline["volatility"] / np.sqrt(252)  # single-day vol
        if daily_vol <= 0:
            return None

        z_score = abs(intraday_return) / daily_vol
        if z_score >= threshold:
            signal = {
                "ticker": ticker,
                "signal_type": "price_spike",
                "value": intraday_return,
                "magnitude": z_score,
                "threshold": threshold,
                "timestamp": bars.index[-1].isoformat(),
            }
            logger.info("Price spike detected for %s: z=%.2f", ticker, z_score)
            return signal

    except Exception as exc:
        logger.warning("detect_price_spike failed for %s: %s", ticker, exc)

    return None


def detect_volume_surge(ticker: str, threshold: float = 3.0) -> Optional[dict]:
    """Detect a volume surge vs the 30-day average daily volume.

    A surge is defined as: today's cumulative volume > threshold * avg_daily_volume.

    Returns a signal dict or None if no surge detected.
    """
    logger.debug("detect_volume_surge(%s, threshold=%.2f)", ticker, threshold)
    try:
        baseline = compute_baseline(ticker)
        avg_vol = baseline["avg_volume"]
        if avg_vol <= 0:
            return None

        bars = get_price_bars(ticker, period="1d", interval="1m")
        if bars.empty:
            return None

        today_volume = float(bars["Volume"].sum())
        ratio = today_volume / avg_vol

        if ratio >= threshold:
            signal = {
                "ticker": ticker,
                "signal_type": "volume_surge",
                "value": today_volume,
                "magnitude": ratio,
                "threshold": threshold,
                "timestamp": bars.index[-1].isoformat(),
            }
            logger.info("Volume surge detected for %s: ratio=%.2f", ticker, ratio)
            return signal

    except Exception as exc:
        logger.warning("detect_volume_surge failed for %s: %s", ticker, exc)

    return None
