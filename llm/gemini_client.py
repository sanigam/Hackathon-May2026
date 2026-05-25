"""
llm/gemini_client.py — Google Gemini client with optional function calling.
"""

import json
import logging
import os
from typing import Any, Optional

logger = logging.getLogger(__name__)

_PLACEHOLDERS = {"", "your_key_here", "your-key-here", "changeme", "optional", "xxx", "todo"}

_genai = None
_genai_key: Optional[str] = None


def _api_key() -> str:
    raw = (os.environ.get("GEMINI_API_KEY") or "").strip()
    return "" if raw.lower() in _PLACEHOLDERS else raw


def _model_name() -> str:
    return os.environ.get("GEMINI_MODEL") or "gemini-1.5-flash"


def _get_genai():
    global _genai, _genai_key
    key = _api_key()
    if not key:
        raise RuntimeError("GEMINI_API_KEY is not set")
    if _genai is not None and _genai_key == key:
        return _genai
    try:
        import google.generativeai as genai
    except ImportError as exc:
        raise RuntimeError(
            "google-generativeai package not installed. Run: pip install google-generativeai"
        ) from exc
    genai.configure(api_key=key)
    _genai = genai
    _genai_key = key
    return _genai


def is_available() -> bool:
    return bool(_api_key())


def call(prompt: str, system_prompt: str = "", max_tokens: int = 1024) -> Optional[str]:
    try:
        genai = _get_genai()
        model = genai.GenerativeModel(
            model_name=_model_name(),
            system_instruction=system_prompt or None,
            generation_config={"max_output_tokens": max_tokens},
        )
        response = model.generate_content(prompt)
        return (response.text or "").strip()
    except Exception as exc:
        logger.warning("Gemini call failed: %s", exc)
        return None


def _parts_from_response(response) -> list:
    if not response.candidates:
        return []
    content = response.candidates[0].content
    return list(content.parts) if content and content.parts else []


def call_with_tools(
    goal: str,
    system_prompt: str,
    tool_declarations: list[dict],
    on_tool_call,
    max_steps: int = 8,
    max_tokens: int = 2048,
) -> tuple[Optional[dict], list[dict]]:
    """
    Run a multi-turn ReAct loop with Gemini function calling.

    on_tool_call(name, args) -> result dict (terminal tools return final payload).

    Returns (terminal_result, trace) where trace is a list of step records.
    """
    try:
        genai = _get_genai()
        tools = [{"function_declarations": tool_declarations}]
        model = genai.GenerativeModel(
            model_name=_model_name(),
            system_instruction=system_prompt or None,
            tools=tools,
            generation_config={"max_output_tokens": max_tokens},
        )
        chat = model.start_chat()
        trace: list[dict] = []
        message: Any = goal

        for step in range(max_steps):
            response = chat.send_message(message)
            parts = _parts_from_response(response)
            function_calls = []
            text_parts = []

            for part in parts:
                fc = getattr(part, "function_call", None)
                if fc and getattr(fc, "name", None):
                    args = dict(fc.args) if fc.args else {}
                    function_calls.append({"name": fc.name, "args": args})
                elif getattr(part, "text", None):
                    text_parts.append(part.text)

            if text_parts:
                trace.append({"step": step, "type": "text", "content": " ".join(text_parts)[:500]})

            if not function_calls:
                if text_parts:
                    trace.append({"step": step, "type": "no_tool_exit"})
                break

            response_parts = []
            for fc in function_calls:
                name = fc["name"]
                args = fc["args"]
                trace.append({"step": step, "type": "tool_call", "name": name, "args": args})
                result = on_tool_call(name, args)
                trace.append({"step": step, "type": "tool_result", "name": name, "result": _truncate(result)})

                if name in ("submit_findings", "submit_action_plan"):
                    return result, trace

                payload = result if isinstance(result, dict) else {"data": result}
                response_parts.append(
                    genai.protos.Part(
                        function_response=genai.protos.FunctionResponse(
                            name=name,
                            response=payload,
                        )
                    )
                )

            message = response_parts

        return None, trace
    except Exception as exc:
        logger.warning("Gemini call_with_tools failed: %s", exc)
        return None, [{"error": str(exc)}]


def _truncate(obj: Any, max_len: int = 400) -> Any:
    s = json.dumps(obj, default=str)
    if len(s) <= max_len:
        return obj
    return {"truncated": True, "preview": s[:max_len]}
