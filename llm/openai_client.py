"""
llm/openai_client.py — OpenAI GPT client for Portfolio Guardian.
Uses the openai Python SDK. Provides the same call interface as the router.
"""

import logging
import os
from typing import Optional

logger = logging.getLogger(__name__)

_PLACEHOLDERS = {"", "your_key_here", "your-key-here", "changeme", "optional", "xxx", "todo"}

_client = None
_client_key: Optional[str] = None


def _api_key() -> str:
    raw = (os.environ.get("OPENAI_API_KEY") or "").strip()
    return "" if raw.lower() in _PLACEHOLDERS else raw


def _model() -> str:
    return os.environ.get("OPENAI_MODEL") or "gpt-4o-mini"


def _get_client():
    """Lazily build (and cache) an openai client; rebuild if the key changes."""
    global _client, _client_key
    key = _api_key()
    if not key:
        raise RuntimeError("OPENAI_API_KEY is not set")
    if _client is not None and _client_key == key:
        return _client
    try:
        import openai
    except ImportError as exc:
        raise RuntimeError("openai package not installed. Run: pip install openai") from exc
    _client = openai.OpenAI(api_key=key)
    _client_key = key
    return _client


def is_available() -> bool:
    return bool(_api_key())


def call(prompt: str, system_prompt: str = "", max_tokens: int = 1024) -> Optional[str]:
    """Send a prompt and return the response text, or None on failure."""
    try:
        client = _get_client()
        messages = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": prompt})

        model = _model()
        response = client.chat.completions.create(
            model=model,
            max_tokens=max_tokens,
            messages=messages,
        )
        text = response.choices[0].message.content or ""
        logger.debug(
            "OpenAI call: model=%s input_tokens=%s output_tokens=%s",
            model,
            response.usage.prompt_tokens if response.usage else "?",
            response.usage.completion_tokens if response.usage else "?",
        )
        return text.strip()
    except Exception as exc:
        logger.warning("OpenAI call failed: %s", exc)
        return None
