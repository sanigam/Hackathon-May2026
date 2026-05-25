"""
providers/rss_provider.py — News via Yahoo Finance and Google News RSS feeds.
Provides headline fetching, keyword-based sentiment scoring, and news-shock detection.
ETag / Last-Modified caching avoids redundant downloads.
"""

import hashlib
import logging
import time
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from typing import Optional

import feedparser
import requests

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Feed URL templates
# ---------------------------------------------------------------------------

_YAHOO_RSS = "https://feeds.finance.yahoo.com/rss/2.0/headline?s={ticker}&region=US&lang=en-US"
_GOOGLE_RSS = "https://news.google.com/rss/search?q={ticker}+stock&hl=en-US&gl=US&ceid=US:en"

# ---------------------------------------------------------------------------
# Simple keyword-based sentiment lexicon
# ---------------------------------------------------------------------------

_POSITIVE_WORDS = {
    "beat", "beats", "surge", "surges", "record", "rally", "profit", "profits",
    "growth", "grow", "gain", "gains", "upgrade", "upgraded", "buy", "bullish",
    "strong", "outperform", "exceed", "exceeds", "positive", "up", "rise", "rises",
    "breakthrough", "approved", "approval", "dividend", "partnership", "wins",
    "acquire", "acquisition", "revenue", "innovation", "launch", "launches",
    "boost", "boosts", "expansion", "expands", "optimistic", "confident",
}

_NEGATIVE_WORDS = {
    "miss", "misses", "missed", "loss", "losses", "decline", "declines",
    "drop", "drops", "fall", "falls", "sell", "bearish", "weak", "downgrade",
    "downgraded", "underperform", "negative", "down", "cut", "cuts", "lawsuit",
    "investigation", "fine", "fined", "recall", "recalled", "bankruptcy",
    "layoff", "layoffs", "warning", "warns", "risk", "risks", "concern",
    "concerns", "disappoints", "disappointing", "fraud", "scandal", "probe",
    "short", "overvalued", "volatile", "crash", "correction",
}

# ---------------------------------------------------------------------------
# ETag / Last-Modified cache (in-memory, per URL)
# ---------------------------------------------------------------------------

_etag_cache: dict[str, str] = {}
_lm_cache: dict[str, str] = {}


def _fetch_feed(url: str) -> list[dict]:
    """Download an RSS feed, using ETag / Last-Modified to avoid redundant fetches.

    Returns a list of entry dicts: {title, link, published, summary, source_url}.
    """
    headers: dict[str, str] = {"User-Agent": "PortfolioGuardian/1.0"}
    etag = _etag_cache.get(url)
    lm = _lm_cache.get(url)
    if etag:
        headers["If-None-Match"] = etag
    if lm:
        headers["If-Modified-Since"] = lm

    try:
        resp = requests.get(url, headers=headers, timeout=10)
    except requests.RequestException as exc:
        logger.warning("RSS fetch error for %s: %s", url, exc)
        return []

    if resp.status_code == 304:
        logger.debug("RSS 304 Not Modified for %s", url)
        return []

    if resp.status_code != 200:
        logger.warning("RSS non-200 (%d) for %s", resp.status_code, url)
        return []

    # Update ETag / Last-Modified cache
    if "ETag" in resp.headers:
        _etag_cache[url] = resp.headers["ETag"]
    if "Last-Modified" in resp.headers:
        _lm_cache[url] = resp.headers["Last-Modified"]

    feed = feedparser.parse(resp.text)
    entries = []
    for e in feed.entries:
        published_raw = e.get("published") or e.get("updated") or ""
        try:
            pub_dt = parsedate_to_datetime(published_raw)
            pub_iso = pub_dt.astimezone(timezone.utc).isoformat()
        except Exception:
            pub_iso = datetime.now(timezone.utc).isoformat()

        entries.append(
            {
                "title": e.get("title", "").strip(),
                "url": e.get("link", ""),
                "published": pub_iso,
                "summary": e.get("summary", "").strip(),
                "source_url": url,
            }
        )
    return entries


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def fetch_news(ticker: str, window_minutes: int = 60) -> list[dict]:
    """Fetch recent news headlines for *ticker* from Yahoo Finance and Google News RSS.

    Filters to entries published within the last *window_minutes* minutes.

    Returns a list of dicts with keys: headline, url, published, source.
    """
    cutoff = datetime.now(timezone.utc) - timedelta(minutes=window_minutes)

    yahoo_url = _YAHOO_RSS.format(ticker=ticker)
    google_url = _GOOGLE_RSS.format(ticker=ticker)

    raw: list[dict] = []
    for url in [yahoo_url, google_url]:
        raw.extend(_fetch_feed(url))

    results = []
    seen_titles: set[str] = set()

    for entry in raw:
        title = entry["title"]
        if not title or title in seen_titles:
            continue
        seen_titles.add(title)

        try:
            pub_dt = datetime.fromisoformat(entry["published"])
            if pub_dt.tzinfo is None:
                pub_dt = pub_dt.replace(tzinfo=timezone.utc)
            if pub_dt < cutoff:
                continue
        except Exception:
            pass  # Include articles with unparseable timestamps

        results.append(
            {
                "headline": title,
                "url": entry["url"],
                "published": entry["published"],
                "source": entry.get("source_url", ""),
            }
        )

    logger.debug("fetch_news(%s): %d articles in window", ticker, len(results))
    return results


def compute_sentiment_score(text: str) -> float:
    """Score *text* using a keyword lexicon, returning a float in [-1, 1].

    Positive words contribute +1, negative words -1.  Score is normalised by
    total matched words to stay in range.
    """
    if not text:
        return 0.0

    words = text.lower().split()
    pos = sum(1 for w in words if w.strip(".,!?;:'\"") in _POSITIVE_WORDS)
    neg = sum(1 for w in words if w.strip(".,!?;:'\"") in _NEGATIVE_WORDS)
    total = pos + neg
    if total == 0:
        return 0.0
    return (pos - neg) / total


def detect_news_shock(
    ticker: str,
    baseline_sentiment: float = 0.0,
    threshold: float = 0.3,
    window_minutes: int = 60,
) -> Optional[dict]:
    """Detect a news sentiment shock for *ticker*.

    A shock is detected when the mean sentiment of recent headlines deviates
    from *baseline_sentiment* by more than *threshold*.

    Returns a signal dict or None.
    """
    logger.debug(
        "detect_news_shock(%s, baseline=%.2f, threshold=%.2f)",
        ticker,
        baseline_sentiment,
        threshold,
    )
    try:
        articles = fetch_news(ticker, window_minutes=window_minutes)
        if not articles:
            return None

        scores = [
            compute_sentiment_score(a["headline"] + " " + a.get("summary", ""))
            for a in articles
        ]
        avg_score = sum(scores) / len(scores)
        deviation = avg_score - baseline_sentiment

        if abs(deviation) >= threshold:
            signal = {
                "ticker": ticker,
                "signal_type": "news_shock",
                "value": avg_score,
                "magnitude": abs(deviation),
                "threshold": threshold,
                "article_count": len(articles),
                "headlines": [a["headline"] for a in articles[:5]],
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }
            logger.info(
                "News shock detected for %s: avg_sentiment=%.3f deviation=%.3f",
                ticker,
                avg_score,
                deviation,
            )
            return signal

    except Exception as exc:
        logger.warning("detect_news_shock failed for %s: %s", ticker, exc)

    return None
