"""
agents/orchestrator_agent.py — Gemini orchestrator: brief + synthesis ReAct.
"""

import logging
from datetime import datetime
from typing import Optional

from core.memory import get_baseline, get_recent_lessons
from llm.react_loop import run_react_loop
from llm.router import call_llm
from llm.tools import SYNTHESIS_TOOLS
from prompts import (
    SYSTEM_PROMPT_ORCHESTRATOR_BRIEF,
    SYSTEM_PROMPT_ORCHESTRATOR_SYNTHESIS,
    build_brief_goal,
    build_synthesis_goal,
)

logger = logging.getLogger(__name__)


class OrchestratorAgent:
    """AI orchestrator for investigation briefs and plan synthesis."""

    def __init__(self, policies: dict) -> None:
        self.policies = policies

    def brief_investigation(self, anomaly: dict) -> str:
        """One-shot (or text) brief before parallel investigators run."""
        ticker = anomaly.get("ticker", "UNKNOWN")
        baseline = get_baseline(ticker)
        lessons = get_recent_lessons(ticker, limit=5)
        goal = build_brief_goal(anomaly, baseline, lessons)

        from llm.agentic import agentic_mode_enabled

        if not agentic_mode_enabled():
            return self._default_brief(anomaly)

        text = call_llm(goal, max_tokens=512, system_prompt=SYSTEM_PROMPT_ORCHESTRATOR_BRIEF)
        return text or self._default_brief(anomaly)

    def synthesize_plan(
        self,
        anomaly: dict,
        investigator_results: list[dict],
        brief: str,
        session_id: str,
    ) -> Optional[dict]:
        """ReAct synthesis via submit_action_plan. Returns None if ReAct fails."""
        ticker = anomaly.get("ticker", "UNKNOWN")
        goal = build_synthesis_goal(ticker, anomaly, brief, investigator_results, self.policies)
        terminal = run_react_loop(
            goal=goal,
            system_prompt=SYSTEM_PROMPT_ORCHESTRATOR_SYNTHESIS,
            allowed_tools=SYNTHESIS_TOOLS,
        )

        if not terminal or not isinstance(terminal, dict):
            return None

        if not terminal.get("plan_id"):
            terminal["plan_id"] = (
                f"plan_{ticker}_{datetime.utcnow().strftime('%Y%m%d%H%M%S')}"
            )
        terminal["ticker"] = ticker
        terminal["created_at"] = datetime.utcnow().isoformat()
        terminal["confidence"] = float(terminal.get("confidence", 0.7))
        terminal["impact_usd"] = float(terminal.get("impact_usd", 0))
        terminal["contradictions"] = terminal.get("contradictions") or []
        terminal["steps"] = terminal.get("steps") or []

        min_conf = float(self.policies.get("auto_execute_min_confidence", 0.85))
        max_impact = float(self.policies.get("auto_execute_max_impact_usd", 250))
        if "needs_approval" not in terminal:
            terminal["needs_approval"] = (
                terminal["confidence"] < min_conf
                or terminal["impact_usd"] > max_impact
                or bool(terminal["contradictions"])
            )

        logger.info(
            "OrchestratorAgent: synthesized plan for %s confidence=%.2f",
            ticker,
            terminal["confidence"],
        )
        return terminal

    @staticmethod
    def _default_brief(anomaly: dict) -> str:
        ticker = anomaly.get("ticker", "UNKNOWN")
        sev = anomaly.get("severity", "watch")
        types = anomaly.get("signal_types", [])
        return (
            f"- {ticker}: severity={sev}; focus on {types}\n"
            f"- Market: verify price/volume vs baseline\n"
            f"- Sentiment: scan headlines for catalyst\n"
            f"- Risk: check position size and VaR limits\n"
            f"- Documents: recent 8-K / 10-Q filings"
        )
