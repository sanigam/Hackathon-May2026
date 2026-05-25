"""
llm/investigator_helpers.py — Shared agentic investigation path for specialist agents.
"""

import logging
from typing import Callable, FrozenSet, Optional

from core.memory import get_baseline, get_recent_lessons
from llm.agentic import agentic_mode_enabled
from llm.react_loop import run_react_loop

logger = logging.getLogger(__name__)


def run_investigator_react(
    agent_name: str,
    agent_id: str,
    system_prompt: str,
    build_goal: Callable[..., str],
    allowed_tools: FrozenSet[str],
    anomaly: dict,
    session_id: str,
    brief: str,
    policies: dict,
    rule_fallback: Callable[[], dict],
) -> Optional[dict]:
    """
    Run agentic ReAct investigation with this agent's dedicated system prompt.

    agent_id: key in prompts.AGENT_SYSTEM_PROMPTS (for logging / future fine-tune routing).
    build_goal: prompts.build_*_investigator_goal function for this specialist.
    """
    if not agentic_mode_enabled():
        return None

    ticker = anomaly.get("ticker", "UNKNOWN")
    baseline = get_baseline(ticker)
    lessons = get_recent_lessons(ticker, limit=5)

    goal = build_goal(ticker, anomaly, brief, baseline, lessons, policies)

    terminal = run_react_loop(
        goal=goal,
        system_prompt=system_prompt,
        allowed_tools=allowed_tools,
        on_terminal=lambda _n, payload: logger.info(
            "%s (%s): submit_findings confidence=%.2f",
            agent_name,
            agent_id,
            float(payload.get("confidence", 0)),
        ),
    )

    if terminal and isinstance(terminal, dict) and terminal.get("summary"):
        return terminal

    logger.info("%s: ReAct returned no terminal findings — using rule fallback", agent_name)
    return rule_fallback()
