"""
llm/router.py — Provider-agnostic LLM router for Portfolio Guardian.

Priority order (first key found wins):
  1. GEMINI_API_KEY     → gemini-1.5-flash (required for agentic ReAct + tools)
  2. OPENAI_API_KEY     → used only for reflection/brief if Gemini unset
  3. ANTHROPIC_API_KEY  → same
  4. No key             → rule-based fallbacks only

All agents call `call_llm(prompt)` — they never import a specific SDK directly.
Per-agent prompts: prompts.get_system_prompt(agent_id) or SYSTEM_PROMPT_DEFAULT.
"""

import json
import logging
import os
from typing import Optional

from prompts import SYSTEM_PROMPT_DEFAULT

logger = logging.getLogger(__name__)

# Common placeholder strings that should be treated as "unset"
_PLACEHOLDER_VALUES = {
    "", "your_key_here", "your-key-here", "changeme", "change_me",
    "optional", "optional_fred_key", "optional_hf_token",
    "xxx", "todo", "none", "null",
}


def _env_key(name: str) -> str:
    """Read an env var and return '' if it is missing or a placeholder."""
    raw = (os.environ.get(name) or "").strip()
    if raw.lower() in _PLACEHOLDER_VALUES:
        return ""
    return raw

_SYSTEM_PROMPT = SYSTEM_PROMPT_DEFAULT


def _detect_provider() -> str:
    """Return the first provider whose API key is set to a real (non-placeholder) value."""
    if _env_key("GEMINI_API_KEY"):
        return "gemini"
    if _env_key("OPENAI_API_KEY"):
        return "openai"
    if _env_key("ANTHROPIC_API_KEY"):
        return "anthropic"
    return "none"


def provider_name() -> str:
    """Return the active provider name string."""
    return _detect_provider()


def has_llm() -> bool:
    """Return True if any LLM API key is configured."""
    return _detect_provider() != "none"


def call_llm(prompt: str, max_tokens: int = 1024, system_prompt: str = "") -> Optional[str]:
    """Send *prompt* to the configured LLM provider.

    Returns the response text string, or None if no provider is available
    or the call fails.
    """
    provider = _detect_provider()
    sys = system_prompt or _SYSTEM_PROMPT

    if provider == "gemini":
        from llm.gemini_client import call as gemini_call
        return gemini_call(prompt, system_prompt=sys, max_tokens=max_tokens)
    if provider == "openai":
        from llm.openai_client import call as openai_call
        return openai_call(prompt, system_prompt=sys, max_tokens=max_tokens)
    if provider == "anthropic":
        return _call_anthropic(prompt, max_tokens, sys)

    logger.debug("call_llm: no LLM provider configured, returning None")
    return None


def _call_anthropic(prompt: str, max_tokens: int, system_prompt: str) -> Optional[str]:
    try:
        import anthropic
        api_key = _env_key("ANTHROPIC_API_KEY")
        if not api_key:
            return None
        model = os.environ.get("ANTHROPIC_MODEL") or "claude-3-5-sonnet-20241022"
        client = anthropic.Anthropic(api_key=api_key)
        response = client.messages.create(
            model=model,
            max_tokens=max_tokens,
            system=[
                {
                    "type": "text",
                    "text": system_prompt,
                    "cache_control": {"type": "ephemeral"},
                }
            ],
            messages=[{"role": "user", "content": prompt}],
        )
        text = response.content[0].text if response.content else ""
        logger.debug(
            "Anthropic call: model=%s input=%d output=%d cache_create=%s cache_read=%s",
            model,
            response.usage.input_tokens,
            response.usage.output_tokens,
            getattr(response.usage, "cache_creation_input_tokens", "n/a"),
            getattr(response.usage, "cache_read_input_tokens", "n/a"),
        )
        return text.strip()
    except Exception as exc:
        logger.warning("Anthropic call failed: %s", exc)
        return None


def clean_json_response(text: str) -> str:
    """Strip markdown fences from an LLM JSON response."""
    t = text.strip()
    if t.startswith("```"):
        parts = t.split("```")
        t = parts[1] if len(parts) > 1 else t
        if t.startswith("json"):
            t = t[4:]
    return t.strip()


def parse_json_response(text: str, required_keys: set = None) -> Optional[dict]:
    """Parse an LLM JSON response, stripping markdown fences. Returns None on failure."""
    try:
        cleaned = clean_json_response(text)
        data = json.loads(cleaned)
        if required_keys and not required_keys.issubset(data.keys()):
            logger.warning("parse_json_response: missing keys %s", required_keys - data.keys())
            return None
        return data
    except (json.JSONDecodeError, ValueError) as exc:
        logger.warning("parse_json_response: failed to parse JSON: %s", exc)
        return None
