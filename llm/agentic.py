"""
llm/agentic.py — Agentic ReAct is always on when Gemini is configured.

There is no AGENTIC_MODE toggle. Specialists and synthesis use ReAct + tools;
without GEMINI_API_KEY the app uses rule-based fallbacks only.
"""

from llm.router import _env_key, provider_name


def agentic_mode_enabled() -> bool:
    """True when Gemini is the active LLM provider (ReAct + tools required)."""
    return provider_name() == "gemini" and bool(_env_key("GEMINI_API_KEY"))
