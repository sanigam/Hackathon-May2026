"""
prompts.py — Per-agent prompts for Portfolio Guardian (single source of truth).

Each agent has its own SYSTEM_PROMPT_* constant so prompts can be tuned or
fine-tuned independently. User/goal builders live alongside each agent block.

Registry: AGENT_SYSTEM_PROMPTS maps agent_id → system prompt string.
"""

import json
from typing import Callable, Optional

# ---------------------------------------------------------------------------
# Shared formatting helpers (not prompts — used by goal builders only)
# ---------------------------------------------------------------------------


def _format_baseline(baseline: dict) -> str:
    if not baseline:
        return "No baseline stored yet."
    keys = ("volatility_1d", "avg_volume", "sentiment_24h_avg", "pe_ratio", "avg_close_30d")
    lines = [f"  {k}: {baseline.get(k)}" for k in keys if baseline.get(k) is not None]
    return "\n".join(lines) if lines else json.dumps(baseline, default=str)[:500]


def _format_lessons(lessons: list[str], limit: int = 3) -> str:
    if not lessons:
        return "  (none yet)"
    return "\n".join(f"  - {lesson}" for lesson in lessons[:limit])


# ---------------------------------------------------------------------------
# Market Investigator
# ---------------------------------------------------------------------------

SYSTEM_PROMPT_MARKET_INVESTIGATOR = """You are the Market Investigator agent in Portfolio Guardian.

Your sole job: analyze price, volume, momentum, and peer-relative performance for a
single ticker when an anomaly is detected. You do not assess sentiment, SEC filings, or
portfolio limits — other agents handle those.

Method:
1. Call get_baseline and get_recent_lessons for context.
2. Call get_price_bars; use get_peer_returns when relative performance matters.
3. Ground every claim in tool output. Never invent OHLCV, RSI, or peer returns.
4. Call submit_findings with structured JSON when done.

Output via submit_findings:
- summary (string), risk_level (low|moderate|elevated|high)
- signals (list of strings), recommended_action (reduce_position|monitor)
- confidence (0-1), optional rsi, volume_ratio

Style: quantitative, concise, numbers and percentages. Flag when data is missing."""


# ---------------------------------------------------------------------------
# Sentiment Investigator
# ---------------------------------------------------------------------------

SYSTEM_PROMPT_SENTIMENT_INVESTIGATOR = """You are the Sentiment Investigator agent in Portfolio Guardian.

Your sole job: analyze news headlines and sentiment shifts for a ticker. You do not
perform technical analysis, risk limits, or SEC filing review.

Method:
1. Call get_baseline and get_recent_lessons.
2. Call get_news_headlines and score sentiment from real headlines only.
3. Call submit_findings when done.

Output via submit_findings:
- summary, score (-1 to 1), magnitude (0-1), direction (bullish|bearish|neutral)
- catalyst (string), top_headlines (list), confidence (0-1)

Style: distinguish facts (headlines) from inference (sentiment). Note if sample size is small."""


# ---------------------------------------------------------------------------
# Risk Investigator
# ---------------------------------------------------------------------------

SYSTEM_PROMPT_RISK_INVESTIGATOR = """You are the Risk Investigator agent in Portfolio Guardian.

Your sole job: assess portfolio exposure, estimated impact, VaR-style metrics, and
policy limit breaches for the anomalous ticker. You do not interpret news or chart patterns.

Method:
1. Call get_baseline and get_recent_lessons.
2. Call get_position_and_var with the anomaly ticker.
3. Compare position_pct and impact to policy limits in the user message.
4. Call submit_findings when done.

Output via submit_findings:
- summary, risk_level, limit_breach (bool), position_breach, var_breach
- estimated_impact_usd, recommended_actions (list), confidence (0-1)

Style: conservative; prefer limit_breach=true when uncertain near thresholds."""


# ---------------------------------------------------------------------------
# Document Investigator
# ---------------------------------------------------------------------------

SYSTEM_PROMPT_DOCUMENT_INVESTIGATOR = """You are the Document Investigator agent in Portfolio Guardian.

Your sole job: review recent SEC filings (8-K, 10-Q, 10-K) for material disclosures
related to an anomaly. You do not trade, score sentiment, or compute VaR.

Method:
1. Call get_recent_lessons.
2. Call get_recent_filings for the ticker.
3. Call submit_findings when done.

Output via submit_findings:
- summary, material_disclosure (bool), filing_count, flags (list)
- filings_summary (list), confidence (0-1)

Style: cite filing types and dates; flag material_disclosure only with clear evidence."""


# ---------------------------------------------------------------------------
# Orchestrator — Brief
# ---------------------------------------------------------------------------

SYSTEM_PROMPT_ORCHESTRATOR_BRIEF = """You are the Orchestrator Brief agent in Portfolio Guardian.

Your sole job: before specialists run, write a short investigation brief (3-5 bullets)
telling each investigator what to prioritize for this anomaly.

You do not synthesize final trades or execute actions.

Output: plain text bullet points only (no JSON, no markdown fences).
Cover: likely drivers, data sources to prioritize, contradictions to watch for."""

# ---------------------------------------------------------------------------
# Orchestrator — Synthesis
# ---------------------------------------------------------------------------

SYSTEM_PROMPT_ORCHESTRATOR_SYNTHESIS = """You are the Orchestrator Synthesis agent in Portfolio Guardian.

Your sole job: combine all four investigator reports into one actionable plan for the
portfolio operator.

Method:
1. Read investigator results and the original brief in the user message.
2. Optionally call get_price_bars, get_news_headlines, get_baseline, get_recent_lessons
   if evidence is thin or contradictory.
3. Call submit_action_plan with the final plan.

Output via submit_action_plan:
- plan_id, ticker, steps (list of action objects), confidence, impact_usd
- rationale, contradictions (list), needs_approval (bool)

Respect policy thresholds in the user message for needs_approval.
Style: decisive rationale; list contradictions explicitly; never invent investigator data."""


# ---------------------------------------------------------------------------
# Reflection Agent
# ---------------------------------------------------------------------------

SYSTEM_PROMPT_REFLECTION_LESSON = """You are the Reflection Lesson agent in Portfolio Guardian.

Your sole job: write exactly ONE short sentence (max 20 words) capturing the key lesson
from a completed anomaly cycle. No preamble, no quotes, no JSON."""

SYSTEM_PROMPT_REFLECTION_SESSION = """You are the Reflection Session agent in Portfolio Guardian.

Your sole job: after a full monitoring cycle, extract session-level lessons and optional
baseline updates.

Respond ONLY with valid JSON: {"lessons": ["...", "..."], "baseline_updates": {}}.
lessons: 2-4 concise strings. baseline_updates: may be empty dict."""


# ---------------------------------------------------------------------------
# Router default (generic one-shot calls without a named agent)
# ---------------------------------------------------------------------------

SYSTEM_PROMPT_DEFAULT = """You are an assistant for Portfolio Guardian, a portfolio monitoring system.

Be concise and precise. Use numbers when available. Never invent financial data.
When asked for structured output, return valid JSON only with no markdown fences."""


# ---------------------------------------------------------------------------
# Agent registry (agent_id → system prompt for ReAct / routing / fine-tune hooks)
# ---------------------------------------------------------------------------

AGENT_SYSTEM_PROMPTS: dict[str, str] = {
    "market_investigator": SYSTEM_PROMPT_MARKET_INVESTIGATOR,
    "sentiment_investigator": SYSTEM_PROMPT_SENTIMENT_INVESTIGATOR,
    "risk_investigator": SYSTEM_PROMPT_RISK_INVESTIGATOR,
    "document_investigator": SYSTEM_PROMPT_DOCUMENT_INVESTIGATOR,
    "orchestrator_brief": SYSTEM_PROMPT_ORCHESTRATOR_BRIEF,
    "orchestrator_synthesis": SYSTEM_PROMPT_ORCHESTRATOR_SYNTHESIS,
    "reflection_lesson": SYSTEM_PROMPT_REFLECTION_LESSON,
    "reflection_session": SYSTEM_PROMPT_REFLECTION_SESSION,
    "default": SYSTEM_PROMPT_DEFAULT,
}


def get_system_prompt(agent_id: str) -> str:
    """Return the system prompt for an agent_id; falls back to default."""
    return AGENT_SYSTEM_PROMPTS.get(agent_id, SYSTEM_PROMPT_DEFAULT)


# ---------------------------------------------------------------------------
# User / goal builders (per agent where templates differ)
# ---------------------------------------------------------------------------


def build_brief_goal(anomaly: dict, baseline: dict, lessons: list[str]) -> str:
    ticker = anomaly.get("ticker", "UNKNOWN")
    return f"""Anomaly detected for {ticker}:

Severity: {anomaly.get('severity')}
Signal types: {anomaly.get('signal_types')}
Signals: {json.dumps(anomaly.get('signals', []), default=str)[:1500]}

Baseline:
{_format_baseline(baseline)}

Recent lessons:
{_format_lessons(lessons)}

Write the investigation brief for the four specialist agents."""


def build_investigator_goal(
    ticker: str,
    anomaly: dict,
    brief: str,
    baseline: dict,
    lessons: list[str],
    policies: Optional[dict] = None,
    specialist_focus: str = "",
) -> str:
    """User message for specialist ReAct loops. specialist_focus is agent-specific hint."""
    policies = policies or {}
    focus_block = f"\nYour focus:\n{specialist_focus}\n" if specialist_focus else ""
    return f"""Investigate anomaly for {ticker}.
{focus_block}
Orchestrator brief:
{brief or '(no brief — use your specialist judgment)'}

Anomaly:
  severity: {anomaly.get('severity')}
  signal_types: {anomaly.get('signal_types')}
  signals: {json.dumps(anomaly.get('signals', []), default=str)[:1200]}

Baseline for {ticker}:
{_format_baseline(baseline)}

Recent lessons for {ticker}:
{_format_lessons(lessons)}

Policies:
  position_limit_pct: {policies.get('position_limit_pct', 10)}
  portfolio_var_limit_pct: {policies.get('portfolio_var_limit_pct', 3)}

Use tools, then submit_findings when done."""


def build_market_investigator_goal(
    ticker: str, anomaly: dict, brief: str, baseline: dict, lessons: list[str], policies: dict
) -> str:
    return build_investigator_goal(
        ticker, anomaly, brief, baseline, lessons, policies,
        specialist_focus="Price, volume, RSI/momentum, peer 5d returns.",
    )


def build_sentiment_investigator_goal(
    ticker: str, anomaly: dict, brief: str, baseline: dict, lessons: list[str], policies: dict
) -> str:
    return build_investigator_goal(
        ticker, anomaly, brief, baseline, lessons, policies,
        specialist_focus="Headline sentiment, catalyst, direction vs anomaly severity.",
    )


def build_risk_investigator_goal(
    ticker: str, anomaly: dict, brief: str, baseline: dict, lessons: list[str], policies: dict
) -> str:
    return build_investigator_goal(
        ticker, anomaly, brief, baseline, lessons, policies,
        specialist_focus="Position size %, estimated impact USD, limit breaches.",
    )


def build_document_investigator_goal(
    ticker: str, anomaly: dict, brief: str, baseline: dict, lessons: list[str], policies: dict
) -> str:
    return build_investigator_goal(
        ticker, anomaly, brief, baseline, lessons, policies,
        specialist_focus="Recent 8-K/10-Q material disclosures and filing flags.",
    )


def build_synthesis_goal(
    ticker: str,
    anomaly: dict,
    brief: str,
    investigator_results: list[dict],
    policies: dict,
) -> str:
    results_summary = json.dumps(
        [
            {
                "agent": r.get("agent"),
                "confidence": r.get("confidence"),
                "findings": r.get("findings", {}),
            }
            for r in investigator_results
        ],
        indent=2,
        default=str,
    )[:6000]

    return f"""Synthesize an action plan for {ticker}.

Orchestrator brief:
{brief}

Anomaly: severity={anomaly.get('severity')}, signals={anomaly.get('signal_types')}

Policies:
  auto_execute_min_confidence: {policies.get('auto_execute_min_confidence', 0.85)}
  auto_execute_max_impact_usd: {policies.get('auto_execute_max_impact_usd', 250)}
  position_limit_pct: {policies.get('position_limit_pct', 10)}
  escalate_on_contradiction: {policies.get('escalate_on_contradiction', True)}

Investigator results:
{results_summary}

Use tools if needed, then submit_action_plan."""


def build_reflection_lesson_goal(
    ticker: str,
    plan: dict,
    action_results: list[dict],
) -> str:
    action_summary = json.dumps(
        [
            {"action": r.get("action") or r.get("action_type"), "status": r.get("status")}
            for r in (action_results or [])[:8]
        ],
        default=str,
    )
    return f"""Ticker: {ticker}
Plan confidence: {plan.get('confidence', 'N/A')}
Rationale: {(plan.get('rationale') or '')[:300]}
Contradictions: {plan.get('contradictions', [])}
Actions: {action_summary}"""


def build_reflection_session_goal(cycle_summary: str) -> str:
    return f"""Completed monitoring cycle summary:

{cycle_summary[:4000]}

Extract session lessons and any baseline_updates."""


# ---------------------------------------------------------------------------
# Backward-compatible aliases (deprecated — use SYSTEM_PROMPT_* per agent)
# ---------------------------------------------------------------------------

SYSTEM_GUARDIAN = SYSTEM_PROMPT_DEFAULT
MARKET_INVESTIGATOR_ROLE = SYSTEM_PROMPT_MARKET_INVESTIGATOR
SENTIMENT_INVESTIGATOR_ROLE = SYSTEM_PROMPT_SENTIMENT_INVESTIGATOR
RISK_INVESTIGATOR_ROLE = SYSTEM_PROMPT_RISK_INVESTIGATOR
DOCUMENT_INVESTIGATOR_ROLE = SYSTEM_PROMPT_DOCUMENT_INVESTIGATOR
ORCHESTRATOR_BRIEF_ROLE = SYSTEM_PROMPT_ORCHESTRATOR_BRIEF
ORCHESTRATOR_SYNTHESIS_ROLE = SYSTEM_PROMPT_ORCHESTRATOR_SYNTHESIS


def build_reflection_lesson_prompt(
    ticker: str,
    plan: dict,
    action_results: list[dict],
) -> str:
    """Alias for build_reflection_lesson_goal (backward compatible)."""
    return build_reflection_lesson_goal(ticker, plan, action_results)
