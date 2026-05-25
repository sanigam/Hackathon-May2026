"""
agents/risk_investigator.py — Portfolio risk assessment for a detected anomaly.

Computes position exposure, VaR, correlation risk, and impact estimates.
Uses paper_broker for position data and yfinance for correlation.
"""

import json
import logging
import os
from datetime import datetime
from typing import Optional

logger = logging.getLogger(__name__)


class RiskInvestigator:
    """Assesses portfolio-level risk exposure for an anomaly."""

    def __init__(self, policies: dict) -> None:
        self.policies = policies
        from llm.agentic import agentic_mode_enabled
        self.use_agentic = agentic_mode_enabled()
        self.position_limit_pct = policies.get("position_limit_pct", 10.0)
        self.var_limit_pct = policies.get("portfolio_var_limit_pct", 3.0)
        logger.info("RiskInvestigator initialised (agentic=%s)", self.use_agentic)

    def investigate(self, anomaly: dict, session_id: str, brief: str = "") -> dict:
        """Compute risk metrics for the anomaly's ticker and portfolio impact."""
        ticker = anomaly.get("ticker", "UNKNOWN")
        logger.info("RiskInvestigator: assessing risk for %s", ticker)

        self._trace(session_id, anomaly.get("id"), ticker,
                    "thought", f"Computing portfolio risk exposure for {ticker}")

        position_data = self._get_position(ticker)
        risk_metrics = self._compute_risk_metrics(ticker, anomaly, position_data)

        self._trace(session_id, anomaly.get("id"), ticker,
                    "observation",
                    f"Position: {position_data.get('position_pct', 0):.1f}% of portfolio; "
                    f"est_impact=${risk_metrics.get('estimated_impact_usd', 0):.0f}")

        if self.use_agentic:
            findings = self._agentic_risk(
                ticker, anomaly, position_data, risk_metrics, session_id, brief
            )
        else:
            findings = self._rule_risk(ticker, anomaly, position_data, risk_metrics)

        self._trace(session_id, anomaly.get("id"), ticker,
                    "decision",
                    f"Risk assessment: level={findings.get('risk_level')} "
                    f"breach_limit={findings.get('limit_breach')}")

        return {
            "agent": "RiskInvestigator",
            "ticker": ticker,
            "findings": findings,
            "confidence": findings.get("confidence", 0.65),
            "position_data": position_data,
            "risk_metrics": risk_metrics,
            "timestamp": datetime.utcnow().isoformat(),
        }

    def _get_position(self, ticker: str) -> dict:
        """Get current position size from paper broker."""
        try:
            from execution.paper_broker import PaperBroker
            broker = PaperBroker()
            portfolio = broker.get_portfolio()
            total_value = broker.get_total_value()

            if ticker not in portfolio:
                return {
                    "ticker": ticker,
                    "shares": 0,
                    "market_value": 0.0,
                    "position_pct": 0.0,
                    "total_portfolio_value": total_value,
                    "in_portfolio": False,
                }

            pos = portfolio[ticker]
            position_pct = (pos["market_value"] / total_value * 100) if total_value > 0 else 0.0

            return {
                "ticker": ticker,
                "shares": pos["shares"],
                "current_price": pos["current_price"],
                "cost_basis": pos["cost_basis"],
                "market_value": pos["market_value"],
                "pnl_pct": pos["pnl_pct"],
                "position_pct": round(position_pct, 2),
                "total_portfolio_value": total_value,
                "in_portfolio": True,
            }
        except Exception as exc:
            logger.warning("Position fetch failed for %s: %s", ticker, exc)
            return {
                "ticker": ticker,
                "shares": 0,
                "market_value": 0.0,
                "position_pct": 0.0,
                "total_portfolio_value": 100000.0,
                "in_portfolio": False,
                "error": str(exc),
            }

    def _compute_risk_metrics(self, ticker: str, anomaly: dict, position_data: dict) -> dict:
        """Compute VaR estimate, correlation risk, and impact."""
        market_value = position_data.get("market_value", 0.0)
        position_pct = position_data.get("position_pct", 0.0)

        # Estimate move size from signals
        signals = anomaly.get("signals", [])
        max_move_pct = 0.05  # default 5% scenario

        for sig in signals:
            sig_type = sig.get("signal_type", sig.get("type", ""))
            value = abs(float(sig.get("value", sig.get("magnitude", 0)) or 0))
            if sig_type in ("price_spike", "price") and value > 0:
                max_move_pct = max(max_move_pct, value / 100.0 if value > 1 else value)
            elif sig_type in ("macro_shock", "macro") and value > 0:
                max_move_pct = max(max_move_pct, 0.08)

        estimated_impact_usd = market_value * max_move_pct
        total_value = position_data.get("total_portfolio_value", 100000.0)
        impact_pct_of_portfolio = (estimated_impact_usd / total_value * 100) if total_value > 0 else 0.0

        # Check limit breaches
        position_limit_breach = position_pct > self.position_limit_pct
        var_breach = impact_pct_of_portfolio > self.var_limit_pct

        return {
            "max_move_scenario_pct": round(max_move_pct * 100, 2),
            "estimated_impact_usd": round(estimated_impact_usd, 2),
            "impact_pct_of_portfolio": round(impact_pct_of_portfolio, 4),
            "position_limit_breach": position_limit_breach,
            "var_limit_breach": var_breach,
            "position_limit_pct": self.position_limit_pct,
            "var_limit_pct": self.var_limit_pct,
        }

    def _rule_risk(self, ticker: str, anomaly: dict, position_data: dict, risk_metrics: dict) -> dict:
        """Rule-based risk assessment."""
        severity = anomaly.get("severity", "watch")
        position_pct = position_data.get("position_pct", 0.0)
        impact_usd = risk_metrics.get("estimated_impact_usd", 0.0)
        position_breach = risk_metrics.get("position_limit_breach", False)
        var_breach = risk_metrics.get("var_limit_breach", False)

        # Determine risk level
        if severity == "act" and (position_breach or var_breach):
            risk_level = "critical"
            confidence = 0.88
        elif severity == "act" or var_breach:
            risk_level = "high"
            confidence = 0.78
        elif severity == "watch" or position_breach:
            risk_level = "elevated"
            confidence = 0.68
        else:
            risk_level = "moderate"
            confidence = 0.55

        actions = []
        if position_breach:
            actions.append(f"Reduce {ticker} position from {position_pct:.1f}% to below {self.position_limit_pct}%")
        if var_breach:
            actions.append(f"Estimated impact ${impact_usd:.0f} exceeds VaR limit — consider hedge or trim")
        if not actions:
            actions.append("Monitor position; no immediate action required")

        return {
            "summary": (
                f"Risk assessment for {ticker}: {risk_level} risk. "
                f"Position: {position_pct:.1f}% of portfolio, "
                f"estimated impact: ${impact_usd:.0f}."
            ),
            "risk_level": risk_level,
            "limit_breach": position_breach or var_breach,
            "position_breach": position_breach,
            "var_breach": var_breach,
            "estimated_impact_usd": impact_usd,
            "recommended_actions": actions,
            "confidence": round(confidence, 3),
        }

    def _agentic_risk(
        self,
        ticker: str,
        anomaly: dict,
        position_data: dict,
        risk_metrics: dict,
        session_id: str,
        brief: str,
    ) -> dict:
        from llm.investigator_helpers import run_investigator_react
        from llm.tools import RISK_TOOLS
        from prompts import (
            SYSTEM_PROMPT_RISK_INVESTIGATOR,
            build_risk_investigator_goal,
        )

        def fallback():
            return self._rule_risk(ticker, anomaly, position_data, risk_metrics)

        result = run_investigator_react(
            "RiskInvestigator",
            "risk_investigator",
            SYSTEM_PROMPT_RISK_INVESTIGATOR,
            build_risk_investigator_goal,
            RISK_TOOLS,
            anomaly,
            session_id,
            brief,
            self.policies,
            fallback,
        )
        return result if result else fallback()

    def investigate_ticker(self, ticker: str, anomaly_id: int, portfolio: dict) -> dict:
        """Spec-compatible entry-point: investigate(ticker, anomaly_id, portfolio) -> dict.

        Parameters
        ----------
        ticker     : Ticker symbol.
        anomaly_id : DB anomaly row id.
        portfolio  : {ticker: {shares, cost_basis}} from paper_broker.

        Returns
        -------
        dict with keys: ticker, position_pct, var_estimate_usd,
                        position_limit_breached, var_limit_breached, limit_detail.
        """
        # Build a fake anomaly dict for the internal investigate method
        anomaly = {"ticker": ticker, "id": anomaly_id, "severity": "watch",
                   "signal_types": [], "signals": []}
        result = self.investigate(anomaly, session_id="")
        pos = result.get("position_data", {})
        metrics = result.get("risk_metrics", {})

        # Recompute with the passed-in portfolio if broker is unavailable
        total_value = 0.0
        for t, p in portfolio.items():
            try:
                import yfinance as yf
                price = float(yf.Ticker(t).info.get("regularMarketPrice") or
                              yf.Ticker(t).fast_info.get("lastPrice", 0))
                total_value += p.get("shares", 0) * price
            except Exception:
                pass

        position_value = 0.0
        if ticker in portfolio:
            try:
                import yfinance as yf
                price = float(
                    yf.Ticker(ticker).info.get("regularMarketPrice") or
                    yf.Ticker(ticker).fast_info.get("lastPrice", 0) or 0
                )
                position_value = portfolio[ticker].get("shares", 0) * price
            except Exception:
                position_value = pos.get("market_value", 0.0)

        if total_value == 0.0:
            total_value = pos.get("total_portfolio_value", 100_000.0)
        if position_value == 0.0:
            position_value = pos.get("market_value", 0.0)

        position_pct = (position_value / total_value * 100) if total_value else 0.0

        # 1-day VaR: historical volatility × position value × 1.65 (95% conf)
        try:
            import yfinance as yf
            hist = yf.Ticker(ticker).history(period="20d", interval="1d")
            if hist is not None and len(hist) >= 5:
                daily_vol = float(hist["Close"].pct_change().dropna().std())
                var_estimate_usd = daily_vol * position_value * 1.65
            else:
                var_estimate_usd = 0.05 * position_value * 1.65
        except Exception:
            var_estimate_usd = 0.05 * position_value * 1.65

        position_limit_pct = float(self.policies.get("position_limit_pct", 10.0))
        var_limit_pct = float(self.policies.get("portfolio_var_limit_pct", 3.0))
        var_limit_usd = total_value * var_limit_pct / 100.0

        position_limit_breached = position_pct > position_limit_pct
        var_limit_breached = var_estimate_usd > var_limit_usd

        limit_detail = ""
        if position_limit_breached:
            limit_detail += (
                f"Position {position_pct:.1f}% exceeds limit {position_limit_pct}%. "
            )
        if var_limit_breached:
            limit_detail += (
                f"VaR ${var_estimate_usd:.0f} exceeds limit ${var_limit_usd:.0f}."
            )
        if not limit_detail:
            limit_detail = "No policy limits breached."

        return {
            "ticker": ticker,
            "position_pct": round(position_pct, 3),
            "var_estimate_usd": round(var_estimate_usd, 2),
            "position_limit_breached": position_limit_breached,
            "var_limit_breached": var_limit_breached,
            "limit_detail": limit_detail.strip(),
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
                    VALUES (?, 'RiskInvestigator', ?, ?)
                    """,
                    (anomaly_id, event_type, content),
                )
                conn.commit()
            bus.publish("agent_thought",
                        {"agent": "RiskInvestigator", "ticker": ticker,
                         "event_type": event_type, "content": content})
        except Exception as exc:
            logger.debug("Trace write failed: %s", exc)
