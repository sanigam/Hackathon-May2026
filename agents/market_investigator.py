"""
agents/market_investigator.py — Investigates price/volume anomalies for a ticker.

Fetches 5-day 1h OHLCV data, computes technical context, and produces a
structured investigation report. Uses Claude if ANTHROPIC_API_KEY is set;
falls back to rule-based analysis otherwise.
"""

import json
import logging
import os
from datetime import datetime
from typing import Optional

logger = logging.getLogger(__name__)

# Hardcoded peer map used for relative performance comparison
PEERS: dict[str, list[str]] = {
    "NVDA":  ["AMD", "INTC", "QCOM"],
    "AMD":   ["NVDA", "INTC", "QCOM"],
    "INTC":  ["NVDA", "AMD", "QCOM"],
    "AAPL":  ["MSFT", "GOOGL", "META"],
    "MSFT":  ["AAPL", "GOOGL", "META"],
    "GOOGL": ["AAPL", "MSFT", "META"],
    "META":  ["AAPL", "MSFT", "GOOGL"],
    "AMZN":  ["MSFT", "GOOGL", "SHOP"],
    "TSLA":  ["F", "GM", "RIVN"],
    "JPM":   ["BAC", "GS", "MS"],
    "BAC":   ["JPM", "GS", "WFC"],
    "GS":    ["JPM", "MS", "BAC"],
    "XOM":   ["CVX", "COP", "BP"],
    "CVX":   ["XOM", "COP", "SLB"],
}


class MarketInvestigator:
    """Investigates price and volume anomalies using market data."""

    def __init__(self, policies: dict) -> None:
        self.policies = policies
        from llm.agentic import agentic_mode_enabled
        self.use_agentic = agentic_mode_enabled()
        logger.info("MarketInvestigator initialised (agentic=%s)", self.use_agentic)

    def investigate(self, anomaly: dict, session_id: str, brief: str = "") -> dict:
        """
        Perform market investigation for an anomaly.

        Parameters
        ----------
        anomaly : dict  — anomaly record with keys: ticker, severity, signals, id
        session_id : str

        Returns
        -------
        dict with keys: agent, ticker, findings, confidence, raw_data
        """
        ticker = anomaly.get("ticker", "UNKNOWN")
        logger.info("MarketInvestigator: investigating %s  session=%s", ticker, session_id)

        self._trace(session_id, anomaly.get("id"), ticker,
                    "thought", f"Starting market investigation for {ticker}")

        market_data = self._fetch_market_data(ticker)
        technicals = self._compute_technicals(market_data)

        bar_count = len(market_data.get("bars", []))
        rsi = technicals.get("rsi")
        vol_ratio = technicals.get("volume_ratio")
        if isinstance(rsi, (int, float)) and isinstance(vol_ratio, (int, float)):
            obs_msg = (
                f"Fetched {bar_count} bars; "
                f"RSI={rsi:.1f} vol_ratio={vol_ratio:.2f}"
            )
        else:
            obs_msg = f"Fetched market data for {ticker}"
        self._trace(session_id, anomaly.get("id"), ticker, "observation", obs_msg)

        if self.use_agentic:
            findings = self._agentic_analysis(
                ticker, anomaly, technicals, session_id, brief
            )
        else:
            findings = self._rule_based_analysis(ticker, anomaly, technicals)

        self._trace(session_id, anomaly.get("id"), ticker,
                    "decision", f"Market investigation complete: confidence={findings.get('confidence', 0):.2f}")

        return {
            "agent": "MarketInvestigator",
            "ticker": ticker,
            "findings": findings,
            "confidence": findings.get("confidence", 0.5),
            "raw_data": market_data,
            "technicals": technicals,
            "timestamp": datetime.utcnow().isoformat(),
        }

    def _fetch_market_data(self, ticker: str) -> dict:
        """Fetch 5-day 1h OHLCV bars for ticker."""
        try:
            import yfinance as yf
            stock = yf.Ticker(ticker)
            hist = stock.history(period="5d", interval="1h")
            if hist.empty:
                return {"ticker": ticker, "bars": [], "error": "No data"}

            bars = []
            for ts, row in hist.iterrows():
                bars.append({
                    "timestamp": str(ts),
                    "open": float(row["Open"]),
                    "high": float(row["High"]),
                    "low": float(row["Low"]),
                    "close": float(row["Close"]),
                    "volume": float(row["Volume"]),
                })
            return {"ticker": ticker, "bars": bars, "error": None}
        except Exception as exc:
            logger.warning("Market data fetch failed for %s: %s", ticker, exc)
            return {"ticker": ticker, "bars": [], "error": str(exc)}

    def _compute_technicals(self, market_data: dict) -> dict:
        """Compute RSI, volume ratio, price momentum."""
        bars = market_data.get("bars", [])
        if len(bars) < 5:
            return {"rsi": 50.0, "volume_ratio": 1.0, "momentum_1h": 0.0, "momentum_1d": 0.0}

        closes = [b["close"] for b in bars]
        volumes = [b["volume"] for b in bars]

        # RSI (14-period simplified)
        rsi = self._compute_rsi(closes, period=min(14, len(closes) - 1))

        # Volume ratio: latest vs 20-bar average
        avg_vol = sum(volumes[:-1]) / max(len(volumes) - 1, 1)
        vol_ratio = volumes[-1] / avg_vol if avg_vol > 0 else 1.0

        # Momentum
        momentum_1h = (closes[-1] - closes[-2]) / closes[-2] if closes[-2] != 0 else 0.0
        momentum_1d = (closes[-1] - closes[-8]) / closes[-8] if len(closes) >= 8 and closes[-8] != 0 else 0.0

        return {
            "rsi": round(rsi, 2),
            "volume_ratio": round(vol_ratio, 4),
            "momentum_1h": round(momentum_1h * 100, 4),
            "momentum_1d": round(momentum_1d * 100, 4),
            "latest_close": closes[-1],
            "bar_count": len(bars),
        }

    def _compute_rsi(self, closes: list[float], period: int = 14) -> float:
        if len(closes) < period + 1:
            return 50.0
        gains, losses = [], []
        for i in range(1, period + 1):
            delta = closes[-period + i] - closes[-period + i - 1]
            gains.append(max(delta, 0))
            losses.append(max(-delta, 0))
        avg_gain = sum(gains) / period
        avg_loss = sum(losses) / period
        if avg_loss == 0:
            return 100.0
        rs = avg_gain / avg_loss
        return 100 - (100 / (1 + rs))

    def _rule_based_analysis(self, ticker: str, anomaly: dict, technicals: dict) -> dict:
        """Keyword/rule-based analysis without LLM."""
        rsi = technicals.get("rsi", 50.0)
        vol_ratio = technicals.get("volume_ratio", 1.0)
        momentum_1h = technicals.get("momentum_1h", 0.0)

        signals = []
        risk_level = "moderate"
        confidence = 0.6

        if rsi > 70:
            signals.append(f"RSI={rsi:.1f} — overbought territory")
            risk_level = "elevated"
            confidence = 0.72
        elif rsi < 30:
            signals.append(f"RSI={rsi:.1f} — oversold territory, potential reversal")
            risk_level = "elevated"
            confidence = 0.70

        if vol_ratio > 3.0:
            signals.append(f"Volume {vol_ratio:.1f}× above average — unusually high activity")
            confidence = min(confidence + 0.1, 0.95)

        if abs(momentum_1h) > 2.0:
            direction = "up" if momentum_1h > 0 else "down"
            signals.append(f"1h momentum {momentum_1h:.1f}% ({direction})")

        if not signals:
            signals.append("No strong technical signals; monitoring recommended")
            risk_level = "low"
            confidence = 0.5

        severity = anomaly.get("severity", "watch")
        if severity == "act":
            risk_level = "high"
            confidence = min(confidence + 0.15, 0.92)

        return {
            "summary": f"Technical analysis for {ticker}: {'; '.join(signals)}",
            "risk_level": risk_level,
            "signals": signals,
            "confidence": round(confidence, 3),
            "recommended_action": "reduce_position" if risk_level in ("elevated", "high") else "monitor",
            "rsi": rsi,
            "volume_ratio": vol_ratio,
        }

    def _agentic_analysis(
        self,
        ticker: str,
        anomaly: dict,
        technicals: dict,
        session_id: str,
        brief: str,
    ) -> dict:
        from llm.investigator_helpers import run_investigator_react
        from llm.tools import MARKET_TOOLS
        from prompts import (
            SYSTEM_PROMPT_MARKET_INVESTIGATOR,
            build_market_investigator_goal,
        )

        def fallback():
            return self._rule_based_analysis(ticker, anomaly, technicals)

        result = run_investigator_react(
            "MarketInvestigator",
            "market_investigator",
            SYSTEM_PROMPT_MARKET_INVESTIGATOR,
            build_market_investigator_goal,
            MARKET_TOOLS,
            anomaly,
            session_id,
            brief,
            self.policies,
            fallback,
        )
        return result if result else fallback()

    def investigate_ticker(self, ticker: str, anomaly_id: int) -> dict:
        """Spec-compatible entry-point: investigate(ticker, anomaly_id) -> dict.

        Returns
        -------
        dict with keys: ticker, price_change_pct (1d, 5d), volume_ratio,
                        peer_comparison, support, resistance, current_price.
        """
        import yfinance as yf

        def _sf(v, d=0.0):
            try:
                return float(v)
            except (TypeError, ValueError):
                return d

        anomaly = {"ticker": ticker, "id": anomaly_id, "severity": "watch",
                   "signal_types": []}
        full = self.investigate(anomaly, session_id="")
        tech = full.get("technicals", {})
        raw = full.get("raw_data", {})
        bars = raw.get("bars", [])
        current_price = tech.get("latest_close") or (bars[-1]["close"] if bars else None)

        # Reconstruct price change pcts from bars
        change_1d = tech.get("momentum_1d") or 0.0   # already in %
        change_5d = None
        if len(bars) >= 2:
            p0 = _sf(bars[0]["close"])
            p1 = _sf(bars[-1]["close"])
            change_5d = (p1 - p0) / p0 * 100 if p0 else 0.0

        # Volume ratio
        vol_ratio = _sf(tech.get("volume_ratio"), 1.0)

        # Support / resistance
        if bars:
            support = min(b["low"] for b in bars)
            resistance = max(b["high"] for b in bars)
        else:
            support = resistance = None

        # Peer comparison
        peers = PEERS.get(ticker.upper(), [])
        peer_comparison: dict = {}
        if change_5d is not None:
            for peer in peers:
                try:
                    ph = yf.Ticker(peer).history(period="5d", interval="1d")
                    if ph is not None and len(ph) >= 2:
                        p0p = _sf(ph["Close"].iloc[0])
                        p1p = _sf(ph["Close"].iloc[-1])
                        if p0p:
                            peer_comparison[peer] = round((p1p - p0p) / p0p * 100, 3)
                except Exception:
                    pass
            if peer_comparison:
                avg_p = sum(peer_comparison.values()) / len(peer_comparison)
                peer_comparison["_ticker_5d"] = round(change_5d, 3)
                peer_comparison["_peer_avg_5d"] = round(avg_p, 3)
                peer_comparison["_relative_performance"] = round(change_5d - avg_p, 3)

        return {
            "ticker": ticker,
            "current_price": current_price,
            "price_change_pct": {"1d": change_1d, "5d": change_5d},
            "volume_ratio": vol_ratio,
            "peer_comparison": peer_comparison,
            "support": support,
            "resistance": resistance,
        }

    def _trace(self, session_id: str, anomaly_id: Optional[int],
               ticker: str, event_type: str, content: str) -> None:
        try:
            from core.database import get_db
            from core.event_bus import bus
            conn = get_db()
            aid = anomaly_id if anomaly_id else -1
            # Only insert if anomaly exists in DB
            if anomaly_id:
                conn.execute(
                    """
                    INSERT INTO trace_events (anomaly_id, agent_name, event_type, content)
                    VALUES (?, 'MarketInvestigator', ?, ?)
                    """,
                    (aid, event_type, content),
                )
                conn.commit()
            bus.publish("agent_thought",
                        {"agent": "MarketInvestigator", "ticker": ticker,
                         "event_type": event_type, "content": content})
        except Exception as exc:
            logger.debug("Trace write failed: %s", exc)
