"""
agents/decision_agent.py — Synthesises investigator results into an action plan.

Takes all 4 investigator findings, weighs evidence, and produces a
structured plan with confidence score, impact estimate, and rationale.
Falls back to heuristic synthesis without LLM.
"""

import json
import logging
import os
from datetime import datetime
from typing import Optional

logger = logging.getLogger(__name__)


class DecisionAgent:
    """Synthesises multi-agent findings into an actionable plan."""

    def __init__(self, policies: dict) -> None:
        self.policies = policies
        from llm.agentic import agentic_mode_enabled
        self.use_agentic = agentic_mode_enabled()
        self.max_react_steps = int(os.environ.get("MAX_REACT_STEPS", "8"))
        logger.info("DecisionAgent initialised (agentic=%s)", self.use_agentic)

    def synthesize(
        self,
        anomaly: dict,
        investigator_results: list[dict],
        session_id: str,
        brief: str = "",
    ) -> dict:
        """
        Synthesise all investigator findings into a plan.

        Parameters
        ----------
        anomaly : dict            — the anomaly that triggered investigation
        investigator_results : list[dict]  — outputs from the 4 investigator agents
        session_id : str

        Returns
        -------
        dict with keys: plan_id, anomaly_id, ticker, steps, confidence, impact_usd,
                        rationale, contradictions, needs_approval, db_id
        """
        ticker = anomaly.get("ticker", "UNKNOWN")
        anomaly_id = anomaly.get("id") or anomaly.get("anomaly_id")

        logger.info("DecisionAgent: synthesising plan for %s  anomaly_id=%s", ticker, anomaly_id)

        self._trace(session_id, anomaly_id, ticker,
                    "thought",
                    f"Synthesising {len(investigator_results)} investigator reports for {ticker}")

        # Aggregate results
        agg = self._aggregate_findings(investigator_results)

        self._trace(session_id, anomaly_id, ticker,
                    "observation",
                    f"Aggregated confidence={agg['avg_confidence']:.2f} "
                    f"risk_level={agg['max_risk_level']} "
                    f"contradictions={len(agg['contradictions'])}")

        if self.use_agentic:
            from agents.orchestrator_agent import OrchestratorAgent

            plan = OrchestratorAgent(self.policies).synthesize_plan(
                anomaly, investigator_results, brief, session_id
            )
            if not plan:
                plan = self._rule_plan(ticker, anomaly, agg)
        else:
            plan = self._rule_plan(ticker, anomaly, agg)

        # Save plan to DB
        db_id = self._save_plan(anomaly_id, plan)
        plan["db_id"] = db_id
        plan["anomaly_id"] = anomaly_id

        self._trace(session_id, anomaly_id, ticker,
                    "decision",
                    f"Plan ready: {len(plan.get('steps', []))} steps, "
                    f"confidence={plan.get('confidence', 0):.2f}, "
                    f"impact=${plan.get('impact_usd', 0):.0f}")

        return plan

    def _aggregate_findings(self, results: list[dict]) -> dict:
        """Aggregate confidence scores, risk levels, and contradictions."""
        confidences = [r.get("confidence", 0.5) for r in results]
        avg_confidence = sum(confidences) / len(confidences) if confidences else 0.5

        risk_levels = []
        recommended_actions = []
        contradictions = []
        impact_estimates = []

        risk_rank = {"low": 0, "moderate": 1, "elevated": 2, "high": 3, "critical": 4}

        for r in results:
            findings = r.get("findings", {})
            rl = findings.get("risk_level", "moderate")
            risk_levels.append(rl)

            action = findings.get("recommended_action") or ""
            if action:
                recommended_actions.append(action)

            actions_list = findings.get("recommended_actions", [])
            recommended_actions.extend(actions_list)

            impact = findings.get("estimated_impact_usd", 0.0) or 0.0
            if impact > 0:
                impact_estimates.append(impact)

        # Find contradictions: agents disagree on action
        unique_actions = set(recommended_actions)
        if "reduce_position" in unique_actions and "monitor" in unique_actions:
            contradictions.append("Market says reduce; sentiment says monitor")
        if "buy" in unique_actions and "sell" in unique_actions:
            contradictions.append("Mixed buy/sell signals across agents")

        max_risk = max(risk_levels, key=lambda x: risk_rank.get(x, 1), default="moderate")
        max_impact = max(impact_estimates) if impact_estimates else 0.0

        return {
            "avg_confidence": round(avg_confidence, 3),
            "max_risk_level": max_risk,
            "recommended_actions": list(set(recommended_actions)),
            "contradictions": contradictions,
            "max_impact_usd": max_impact,
        }

    def _rule_plan(self, ticker: str, anomaly: dict, agg: dict) -> dict:
        """Heuristic plan generation without LLM."""
        severity = anomaly.get("severity", "watch")
        confidence = agg["avg_confidence"]
        risk_level = agg["max_risk_level"]
        impact_usd = agg["max_impact_usd"]
        contradictions = agg["contradictions"]

        steps = []
        auto_execute_min = self.policies.get("auto_execute_min_confidence", 0.85)
        auto_execute_max_impact = self.policies.get("auto_execute_max_impact_usd", 250.0)

        if severity == "act" and confidence >= 0.7:
            if risk_level in ("high", "critical"):
                trim_pct = 25.0
                steps.append({
                    "action": "trim_position",
                    "ticker": ticker,
                    "pct": trim_pct,
                    "reason": f"Risk level {risk_level} — reduce exposure",
                })
            else:
                trim_pct = 10.0
                steps.append({
                    "action": "trim_position",
                    "ticker": ticker,
                    "pct": trim_pct,
                    "reason": f"Anomaly detected — minor trim for risk management",
                })
            steps.append({
                "action": "notify",
                "channel": "local://slack",
                "message": (
                    f"[Portfolio Guardian] ACTION on {ticker}: {risk_level} risk detected. "
                    f"Trimming {trim_pct}% of position. Confidence={confidence:.0%}"
                ),
            })
        elif severity == "watch":
            steps.append({
                "action": "monitor",
                "ticker": ticker,
                "reason": "Watch-level anomaly — monitoring without trade",
            })
            steps.append({
                "action": "notify",
                "channel": "local://slack",
                "message": (
                    f"[Portfolio Guardian] WATCH alert on {ticker}: "
                    f"{risk_level} risk. No action taken. Confidence={confidence:.0%}"
                ),
            })
        else:
            steps.append({
                "action": "log_only",
                "ticker": ticker,
                "reason": "Info-level signal — logged for baseline learning",
            })

        # Add a reflection note step
        steps.append({
            "action": "save_lesson",
            "ticker": ticker,
            "lesson": (
                f"Anomaly {anomaly.get('anomaly_id', 'N/A')} processed: "
                f"severity={severity} risk={risk_level} confidence={confidence:.2f}"
            ),
        })

        needs_approval = (
            confidence < auto_execute_min
            or impact_usd > auto_execute_max_impact
            or len(contradictions) > 0
        )

        return {
            "plan_id": f"plan_{ticker}_{datetime.utcnow().strftime('%Y%m%d%H%M%S')}",
            "ticker": ticker,
            "steps": steps,
            "confidence": round(confidence, 3),
            "impact_usd": round(impact_usd, 2),
            "rationale": (
                f"Severity: {severity}. Risk level: {risk_level}. "
                f"Based on {len(agg['recommended_actions'])} agent recommendations. "
                + (f"Contradictions: {'; '.join(contradictions)}" if contradictions else "")
            ),
            "contradictions": contradictions,
            "needs_approval": needs_approval,
            "created_at": datetime.utcnow().isoformat(),
        }

    def synthesize_results(
        self,
        ticker: str,
        anomaly_id: int,
        market_result: dict,
        sentiment_result: dict,
        risk_result: dict,
        doc_result: dict,
        policies: dict,
    ) -> dict:
        """Spec-compatible entry-point that takes individual investigator result dicts.

        Converts the four named result dicts into the investigator_results list
        and delegates to the primary synthesize() method.

        Returns the plan dict as described in the spec:
            steps, action_types, confidence, impact_usd, rationale,
            contradictions, data_missing.
        """
        # Wrap the flat result dicts so _aggregate_findings can process them
        def _wrap(agent_name: str, result: Optional[dict]) -> dict:
            if result is None:
                return {"agent": agent_name, "confidence": 0.3,
                        "findings": {"risk_level": "moderate"}}
            # If already wrapped (has 'agent' key), return as-is
            if "agent" in result:
                return result
            # Flat spec-shape dict — wrap it
            return {"agent": agent_name, "confidence": 0.65,
                    "findings": result}

        investigator_results = [
            _wrap("MarketInvestigator", market_result),
            _wrap("SentimentInvestigator", sentiment_result),
            _wrap("RiskInvestigator", risk_result),
            _wrap("DocumentInvestigator", doc_result),
        ]

        data_missing = any(
            r is None for r in [market_result, sentiment_result, risk_result, doc_result]
        )

        # Build a minimal anomaly dict so synthesize() can work
        anomaly = {"ticker": ticker, "id": anomaly_id, "severity": "watch",
                   "signal_types": []}

        # Temporarily override policies if caller passed new ones
        saved_policies = self.policies
        self.policies = {**self.policies, **policies}
        try:
            plan = self.synthesize(anomaly, investigator_results, session_id="")
        finally:
            self.policies = saved_policies

        plan["data_missing"] = data_missing

        # Ensure action_types list parallel to steps list
        if "action_types" not in plan:
            _type_map = {
                "trim_position": "paper_trade",
                "notify":        "slack_alert",
                "monitor":       "log_quality",
                "log_only":      "log_quality",
                "save_lesson":   "log_quality",
                "journal":       "journal_entry",
                "github_issue":  "github_issue",
            }
            plan["action_types"] = [
                _type_map.get(
                    (s.get("action") or "").lower().replace(" ", "_"), "log_quality"
                )
                for s in plan.get("steps", [])
            ]

        return plan

    def needs_human_approval(self, plan: dict, policies: Optional[dict] = None) -> bool:
        """Return True if the plan requires human review before execution.

        A plan needs approval when ANY of the following is true:
        - confidence < 0.85 (or policies['auto_execute_min_confidence'])
        - impact_usd > 250  (or policies['auto_execute_max_impact_usd'])
        - contradictions list is non-empty
        """
        if policies is None:
            policies = self.policies
        min_conf = float(policies.get("auto_execute_min_confidence", 0.85))
        max_impact = float(policies.get("auto_execute_max_impact_usd", 250.0))

        confidence = float(plan.get("confidence", 0.0))
        impact_usd = float(plan.get("impact_usd", 0.0))
        contradictions = plan.get("contradictions", [])

        if confidence < min_conf:
            return True
        if impact_usd > max_impact:
            return True
        if contradictions:
            return True
        return False

    def _save_plan(self, anomaly_id: Optional[int], plan: dict) -> Optional[int]:
        """Persist the plan to the plans DB table."""
        if not anomaly_id:
            return None
        try:
            from core.database import get_db
            conn = get_db()
            cur = conn.execute(
                """
                INSERT INTO plans (anomaly_id, steps_json, confidence, impact_usd, rationale, contradictions)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    anomaly_id,
                    json.dumps(plan.get("steps", [])),
                    plan.get("confidence", 0.5),
                    plan.get("impact_usd", 0.0),
                    plan.get("rationale", ""),
                    json.dumps(plan.get("contradictions", [])),
                ),
            )
            conn.commit()
            return cur.lastrowid
        except Exception as exc:
            logger.warning("Plan save failed: %s", exc)
            return None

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
                    VALUES (?, 'DecisionAgent', ?, ?)
                    """,
                    (anomaly_id, event_type, content),
                )
                conn.commit()
            bus.publish("agent_thought",
                        {"agent": "DecisionAgent", "ticker": ticker,
                         "event_type": event_type, "content": content})
        except Exception as exc:
            logger.debug("Trace write failed: %s", exc)
