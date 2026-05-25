"""
providers/sec_edgar_provider.py — SEC EDGAR filings via public submissions API.
No API key required.  Respects the 10 req/sec rate limit using a simple token bucket.
"""

import logging
import threading
import time
from datetime import datetime, timedelta, timezone
from typing import Optional

import requests

logger = logging.getLogger(__name__)

_BASE_SUBMISSIONS = "https://data.sec.gov/submissions/CIK{cik:010d}.json"
_COMPANY_TICKERS = "https://www.sec.gov/files/company_tickers.json"
_EDGAR_VIEWER = "https://www.sec.gov/Archives/edgar/full-index/"

_HEADERS = {
    "User-Agent": "PortfolioGuardian research@portfolioguardian.local",
    "Accept-Encoding": "gzip, deflate",
}

# ---------------------------------------------------------------------------
# Rate-limiter: max 10 requests per second
# ---------------------------------------------------------------------------

_rate_lock = threading.Lock()
_rate_tokens = 10.0
_rate_last_refill = time.monotonic()
_RATE_LIMIT = 10.0  # tokens per second


def _rate_limited_get(url: str, **kwargs) -> requests.Response:
    """GET *url* respecting the 10 req/sec EDGAR rate limit."""
    global _rate_tokens, _rate_last_refill

    with _rate_lock:
        now = time.monotonic()
        elapsed = now - _rate_last_refill
        _rate_tokens = min(_RATE_LIMIT, _rate_tokens + elapsed * _RATE_LIMIT)
        _rate_last_refill = now

        if _rate_tokens < 1.0:
            sleep_for = (1.0 - _rate_tokens) / _RATE_LIMIT
            time.sleep(sleep_for)
            _rate_tokens = 0.0
        else:
            _rate_tokens -= 1.0

    resp = requests.get(url, headers=_HEADERS, timeout=15, **kwargs)
    resp.raise_for_status()
    return resp


# ---------------------------------------------------------------------------
# CIK lookup cache
# ---------------------------------------------------------------------------

_cik_cache: dict[str, int] = {}


def _get_cik(ticker: str) -> int:
    """Return the integer CIK for *ticker*, fetching from EDGAR if needed."""
    ticker_upper = ticker.upper()
    if ticker_upper in _cik_cache:
        return _cik_cache[ticker_upper]

    resp = _rate_limited_get(_COMPANY_TICKERS)
    data = resp.json()  # {index: {cik_str, title, ticker}}
    for _idx, entry in data.items():
        t = entry.get("ticker", "").upper()
        cik = int(entry.get("cik_str", 0))
        if t and cik:
            _cik_cache[t] = cik

    if ticker_upper not in _cik_cache:
        raise ValueError(f"CIK not found for ticker {ticker}")

    return _cik_cache[ticker_upper]


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def get_recent_filings(
    ticker: str,
    form_types: list[str] | None = None,
    hours_back: int = 24,
) -> list[dict]:
    """Return recent EDGAR filings for *ticker*.

    Filters by *form_types* (default: ['8-K']) and filings within the last
    *hours_back* hours.

    Each result dict has keys: form_type, filed_date, accession_number, filing_url.
    """
    if form_types is None:
        form_types = ["8-K"]

    cutoff = datetime.now(timezone.utc) - timedelta(hours=hours_back)
    logger.debug(
        "get_recent_filings(%s, form_types=%s, hours_back=%d)", ticker, form_types, hours_back
    )

    cik = _get_cik(ticker)
    url = _BASE_SUBMISSIONS.format(cik=cik)

    resp = _rate_limited_get(url)
    data = resp.json()

    recent = data.get("filings", {}).get("recent", {})
    forms = recent.get("form", [])
    filed_dates = recent.get("filingDate", [])
    accessions = recent.get("accessionNumber", [])

    results = []
    for form, date_str, accession in zip(forms, filed_dates, accessions):
        if form not in form_types:
            continue
        try:
            filed_dt = datetime.strptime(date_str, "%Y-%m-%d").replace(
                tzinfo=timezone.utc
            )
        except ValueError:
            continue

        if filed_dt < cutoff:
            continue

        acc_clean = accession.replace("-", "")
        filing_url = (
            f"https://www.sec.gov/Archives/edgar/data/{cik}/"
            f"{acc_clean}/{accession}-index.htm"
        )
        results.append(
            {
                "form_type": form,
                "filed_date": date_str,
                "accession_number": accession,
                "filing_url": filing_url,
                "ticker": ticker,
                "cik": cik,
            }
        )

    logger.debug("Found %d recent filings for %s", len(results), ticker)
    return results


def get_filing_content(filing_url: str) -> str:
    """Download the text content of an EDGAR filing index or document.

    Returns the response body as a UTF-8 string.  For HTML pages this is the
    raw HTML; callers can strip tags as needed.
    """
    logger.debug("get_filing_content(%s)", filing_url)
    try:
        resp = _rate_limited_get(filing_url)
        return resp.text
    except requests.HTTPError as exc:
        logger.warning("Failed to fetch filing content from %s: %s", filing_url, exc)
        raise RuntimeError(f"Could not retrieve filing: {exc}") from exc


def detect_new_filing(ticker: str) -> Optional[dict]:
    """Detect whether a new 8-K (or other significant filing) appeared in the last 24 hours.

    Returns a signal dict or None.
    """
    logger.debug("detect_new_filing(%s)", ticker)
    try:
        filings = get_recent_filings(ticker, form_types=["8-K", "6-K", "SC 13D", "SC 13G"], hours_back=24)
        if not filings:
            return None

        newest = filings[0]
        signal = {
            "ticker": ticker,
            "signal_type": "new_filing",
            "value": 1.0,
            "magnitude": len(filings),
            "threshold": 1.0,
            "form_type": newest["form_type"],
            "filed_date": newest["filed_date"],
            "filing_url": newest["filing_url"],
            "total_filings": len(filings),
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
        logger.info(
            "New filing detected for %s: %s on %s",
            ticker,
            newest["form_type"],
            newest["filed_date"],
        )
        return signal

    except Exception as exc:
        logger.warning("detect_new_filing failed for %s: %s", ticker, exc)

    return None
