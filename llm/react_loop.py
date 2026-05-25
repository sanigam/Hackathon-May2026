"""
llm/react_loop.py — Provider-agnostic ReAct loop (Gemini tools when agentic).
"""

import logging
import os
from typing import Callable, FrozenSet, Optional

from llm.agentic import agentic_mode_enabled
from llm.tools import execute_tool, gemini_tool_declarations, is_terminal_tool

logger = logging.getLogger(__name__)

MAX_REACT_STEPS = int(os.environ.get("MAX_REACT_STEPS", "8"))


def run_react_loop(
    goal: str,
    system_prompt: str,
    allowed_tools: FrozenSet[str],
    on_terminal: Optional[Callable[[str, dict], None]] = None,
    max_steps: int = MAX_REACT_STEPS,
) -> Optional[dict]:
    """
    Run ReAct with Gemini function calling when agentic mode is enabled.
    Returns terminal tool payload (submit_findings / submit_action_plan) or None.
    """
    if not agentic_mode_enabled():
        return None

    declarations = gemini_tool_declarations(allowed_tools)

    def on_tool_call(name: str, args: dict):
        if name not in allowed_tools:
            return {"error": f"Tool {name} not allowed for this agent"}
        result = execute_tool(name, args)
        if is_terminal_tool(name) and on_terminal:
            on_terminal(name, result)
        return result

    from llm.gemini_client import call_with_tools

    terminal, trace = call_with_tools(
        goal=goal,
        system_prompt=system_prompt,
        tool_declarations=declarations,
        on_tool_call=on_tool_call,
        max_steps=max_steps,
    )
    if terminal is None and trace:
        logger.debug("ReAct ended without terminal tool: %d trace events", len(trace))
    return terminal
