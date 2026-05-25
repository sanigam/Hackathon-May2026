"""
agents/sentiment_investigator.py — Analyses news headlines and social signals for a ticker.

Uses yfinance news feed + keyword sentiment scoring as baseline.
Upgrades to Claude-based NLP sentiment when ANTHROPIC_API_KEY is present.
"""

import json
import logging
import os
from datetime import datetime
from typing import Optional

logger = logging.getLogger(__name__)


def _safe_float(val, default: float = 0.0) -> float:
    try:
        return float(val)
    except (TypeError, ValueError):
        return default


_POS_WORDS = {
    "beat", "surge", "record", "growth", "profit", "strong", "positive",
    "upgrade", "buy", "bullish", "innovation", "breakthrough", "partnership",
    "expansion", "dividend", "exceeded", "outperform", "rally", "robust",
}
_NEG_WORDS = {
    "miss", "drop", "loss", "cut", "downgrade", "lawsuit", "recall",
    "decline", "bearish", "sell", "fraud", "investigation", "breach",
    "layoff", "collapse", "warning", "default", "delisted", "bankruptcy",
}


def _keyword_sentiment(text: str) -> float:
    """Returns sentiment in [-1, 1] using word lists."""
    words = set(text.lower().split())
    pos = len(words & _POS_WORDS)
    neg = len(words & _NEG_WORDS)
    total = pos + neg
    if total == 0:
        return 0.0
    return round((pos - neg) / total, 4)


class SentimentInvestigator:
    """Investigates news/social sentiment for a ticker anomaly."""

    def __init__(self, policies: dict) -> None:
        self.policies = policies
        from llm.agentic import agentic_mode_enabled
        self.use_agentic = agentic_mode_enabled()
        logger.info("SentimentInvestigator initialised (agentic=%s)", self.use_agentic)

    def investigate(self, anomaly: dict, session_id: str, brief: str = "") -> dict:
        """Fetch news and compute sentiment analysis."""
        ticker = anomaly.get("ticker", "UNKNOWN")
        logger.info("SentimentInvestigator: investigating %s", ticker)

        self._trace(session_id, anomaly.get("id"), ticker,
                    "thought", f"Fetching news sentiment for {ticker}")

        headlines = self._fetch_headlines(ticker)

        self._trace(session_id, anomaly.get("id"), ticker,
                    "observation", f"Retrieved {len(headlines)} headlines for {ticker}")

        if self.use_agentic and headlines:
            findings = self._agentic_sentiment(ticker, anomaly, headlines, session_id, brief)
        else:
            findings = self._rule_sentiment(ticker, anomaly, headlines)

        self._trace(session_id, anomaly.get("id"), ticker,
                    "decision",
                    f"Sentiment result: score={findings.get('score', 0):.2f} "
                    f"confidence={findings.get('confidence', 0):.2f}")

        return {
            "agent": "SentimentInvestigator",
            "ticker": ticker,
            "findings": findings,
            "confidence": findings.get("confidence", 0.5),
            "headlines": headlines,
            "timestamp": datetime.utcnow().isoformat(),
        }

    def _fetch_headlines(self, ticker: str) -> list[dict]:
        """Fetch recent news items via yfinance."""
        try:
            import yfinance as yf
            stock = yf.Ticker(ticker)
            news = stock.news or []
            items = []
            for item in news[:10]:
                items.append({
                    "title": item.get("title", ""),
                    "publisher": item.get("publisher", ""),
                    "link": item.get("link", ""),
                    "published_at": str(item.get("providerPublishTime", "")),
                })
            return items
        except Exception as exc:
            logger.warning("News fetch failed for %s: %s", ticker, exc)
            return []

    def _rule_sentiment(self, ticker: str, anomaly: dict, headlines: list[dict]) -> dict:
        """Keyword-based sentiment scoring."""
        if not headlines:
            return {
                "summary": f"No recent news found for {ticker}",
                "score": 0.0,
                "magnitude": 0.0,
                "confidence": 0.3,
                "direction": "neutral",
                "top_headlines": [],
            }

        scores = [_keyword_sentiment(h["title"]) for h in headlines]
        avg_score = sum(scores) / len(scores)
        magnitude = sum(abs(s) for s in scores) / len(scores)

        direction = "bullish" if avg_score > 0.1 else "bearish" if avg_score < -0.1 else "neutral"
        confidence = 0.4 + magnitude * 0.4  # Higher magnitude → more confident

        # Incorporate anomaly signals
        signal_types = anomaly.get("signal_types", [])
        if "news_shock" in signal_types:
            confidence = min(confidence + 0.2, 0.90)

        return {
            "summary": (
                f"{ticker} news sentiment: {direction} (score={avg_score:.2f}). "
                f"Analyzed {len(headlines)} headlines."
            ),
            "score": round(avg_score, 4),
            "magnitude": round(magnitude, 4),
            "confidence": round(confidence, 3),
            "direction": direction,
            "top_headlines": [h["title"] for h in headlines[:3]],
            "headline_count": len(headlines),
        }

    def _agentic_sentiment(
        self,
        ticker: str,
        anomaly: dict,
        headlines: list[dict],
        session_id: str,
        brief: str,
    ) -> dict:
        from llm.investigator_helpers import run_investigator_react
        from llm.tools import SENTIMENT_TOOLS
        from prompts import (
            SYSTEM_PROMPT_SENTIMENT_INVESTIGATOR,
            build_sentiment_investigator_goal,
        )

        def fallback():
            return self._rule_sentiment(ticker, anomaly, headlines)

        result = run_investigator_react(
            "SentimentInvestigator",
            "sentiment_investigator",
            SYSTEM_PROMPT_SENTIMENT_INVESTIGATOR,
            build_sentiment_investigator_goal,
            SENTIMENT_TOOLS,
            anomaly,
            session_id,
            brief,
            self.policies,
            fallback,
        )
        return result if result else fallback()

    def investigate_ticker(self, ticker: str, anomaly_id: int) -> dict:
        """Spec-compatible entry-point: investigate(ticker, anomaly_id) -> dict.

        Wraps the primary investigate(anomaly, session_id) method and returns
        the flat dict shape described in the spec.

        Returns
        -------
        dict with keys: ticker, headline_count, avg_sentiment, sentiment_delta,
                        baseline_sentiment, top_headline, headlines
        """
        from core.memory import get_baseline
        anomaly = {"ticker": ticker, "id": anomaly_id, "severity": "watch",
                   "signal_types": []}
        result = self.investigate(anomaly, session_id="")
        findings = result.get("findings", {})
        headlines_raw = result.get("headlines", [])

        baseline_sentiment = _safe_float(
            get_baseline(ticker).get("sentiment_24h_avg"), 0.0
        )
        avg_sentiment = float(findings.get("score", 0.0))
        sentiment_delta = avg_sentiment - baseline_sentiment
        top_headline = (
            headlines_raw[0]["title"] if headlines_raw else
            (findings.get("top_headlines") or [""])[0]
        )
        return {
            "ticker": ticker,
            "headline_count": findings.get("headline_count", len(headlines_raw)),
            "avg_sentiment": avg_sentiment,
            "sentiment_delta": sentiment_delta,
            "baseline_sentiment": baseline_sentiment,
            "top_headline": top_headline,
            "headlines": [h.get("title", h) if isinstance(h, dict) else h
                          for h in headlines_raw],
        }

    def _trace(self, session_id: str, anomaly_id: Optional[int],
               ticker: str, event_type: str, content: str) -> None:
        try:
            from core.database import get_db
            from core.event_bus import bus
            conn = get_db()
            if anomaly_id:
                conn.execute(
                    """
                    INSERT INTO trace_events (anomaly_id, agent_name, event_type, content)
                    VALUES (?, 'SentimentInvestigator', ?, ?)
                    """,
                    (anomaly_id, event_type, content),
                )
                conn.commit()
            bus.publish("agent_thought",
                        {"agent": "SentimentInvestigator", "ticker": ticker,
                         "event_type": event_type, "content": content})
        except Exception as exc:
            logger.debug("Trace write failed: %s", exc)
