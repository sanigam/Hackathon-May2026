"""Tests for agentic tool registry and Gemini requirement (no live API calls)."""

import unittest
from unittest.mock import patch

from llm.tools import (
    MARKET_TOOLS,
    execute_tool,
    gemini_tool_declarations,
    is_terminal_tool,
)
from llm.agentic import agentic_mode_enabled


class TestTools(unittest.TestCase):
    def test_terminal_tools(self):
        self.assertTrue(is_terminal_tool("submit_findings"))
        self.assertTrue(is_terminal_tool("submit_action_plan"))
        self.assertFalse(is_terminal_tool("get_price_bars"))

    def test_gemini_declarations_subset(self):
        decls = gemini_tool_declarations(MARKET_TOOLS)
        names = {d["name"] for d in decls}
        self.assertEqual(names, set(MARKET_TOOLS))

    def test_submit_findings_normalizes(self):
        result = execute_tool(
            "submit_findings",
            {"summary": "test", "confidence": 0.8, "extra": {"risk_level": "high"}},
        )
        self.assertEqual(result["summary"], "test")
        self.assertEqual(result["risk_level"], "high")
        self.assertAlmostEqual(result["confidence"], 0.8)

    def test_unknown_tool(self):
        result = execute_tool("nonexistent_tool", {})
        self.assertIn("error", result)


class TestAgenticRequirement(unittest.TestCase):
    def test_requires_gemini_key(self):
        with patch("llm.agentic.provider_name", return_value="gemini"):
            with patch("llm.agentic._env_key", return_value=""):
                self.assertFalse(agentic_mode_enabled())

    def test_enabled_with_gemini(self):
        with patch("llm.agentic.provider_name", return_value="gemini"):
            with patch("llm.agentic._env_key", return_value="real-key"):
                self.assertTrue(agentic_mode_enabled())

    def test_openai_does_not_enable_agentic(self):
        with patch("llm.agentic.provider_name", return_value="openai"):
            with patch("llm.agentic._env_key", return_value="sk-test"):
                self.assertFalse(agentic_mode_enabled())


if __name__ == "__main__":
    unittest.main()
