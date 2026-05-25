"""
llm/tools.py — Tool registry for ReAct agents (Gemini function calling).
"""

import json
import logging
from typing import Any, Callable, Optional

logger = logging.getLogger(__name__)

# Tool name sets per agent role
MARKET_TOOLS = frozenset({
    "get_baseline", "get_recent_lessons", "get_price_bars", "get_peer_returns", "submit_findings",
})
SENTIMENT_TOOLS = frozenset({
    "get_baseline", "get_recent_lessons", "get_news_headlines", "submit_findings",
})
RISK_TOOLS = frozenset({
    "get_baseline", "get_recent_lessons", "get_position_and_var", "submit_findings",
})
DOCUMENT_TOOLS = frozenset({"get_recent_lessons", "get_recent_filings", "submit_findings"})
SYNTHESIS_TOOLS = frozenset({
    "get_baseline", "get_recent_lessons", "get_price_bars", "get_news_headlines", "submit_action_plan",
})

_TERMINAL_TOOLS = frozenset({"submit_findings", "submit_action_plan"})


def is_terminal_tool(name: str) -> bool:
    return name in _TERMINAL_TOOLS


def _schema_str(prop_type: str, description: str = "") -> dict:
    s: dict = {"type": prop_type}
    if description:
        s["description"] = description
    return s


def _tool_decl(name: str, description: str, properties: dict, required: Optional[list] = None) -> dict:
    return {
        "name": name,
        "description": description,
        "parameters": {
            "type": "object",
            "properties": properties,
            "required": required or list(properties.keys()),
        },
    }


_ALL_DECLARATIONS: dict[str, dict] = {
    "get_baseline": _tool_decl(
        "get_baseline",
        "Fetch stored baseline metrics for a ticker.",
        {"ticker": _schema_str("string", "Stock ticker symbol")},
    ),
    "get_recent_lessons": _tool_decl(
        "get_recent_lessons",
        "Fetch recent lessons learned for a ticker or globally.",
        {
            "ticker": _schema_str("string", "Ticker symbol; omit for global lessons"),
            "limit": _schema_str("integer", "Max lessons to return"),
        },
        required=[],
    ),
    "get_price_bars": _tool_decl(
        "get_price_bars",
        "Fetch recent OHLCV bars and technical summary for a ticker.",
        {"ticker": _schema_str("string", "Stock ticker symbol")},
    ),
    "get_peer_returns": _tool_decl(
        "get_peer_returns",
        "Compare 5-day returns vs peer tickers.",
        {"ticker": _schema_str("string", "Stock ticker symbol")},
    ),
    "get_news_headlines": _tool_decl(
        "get_news_headlines",
        "Fetch recent news headlines for a ticker.",
        {"ticker": _schema_str("string", "Stock ticker symbol")},
    ),
    "get_position_and_var": _tool_decl(
        "get_position_and_var",
        "Get paper portfolio position and risk metrics for a ticker.",
        {"ticker": _schema_str("string", "Stock ticker symbol")},
    ),
    "get_recent_filings": _tool_decl(
        "get_recent_filings",
        "Fetch recent SEC filings metadata for a ticker.",
        {"ticker": _schema_str("string", "Stock ticker symbol")},
    ),
    "submit_findings": _tool_decl(
        "submit_findings",
        "Terminal: submit structured investigation findings as JSON fields.",
        {
            "summary": _schema_str("string"),
            "confidence": _schema_str("number", "0-1"),
            "risk_level": _schema_str("string", "low|moderate|elevated|high"),
            "signals": _schema_str("array", "List of signal strings"),
            "recommended_action": _schema_str("string"),
            "score": _schema_str("number", "Sentiment score -1 to 1"),
            "direction": _schema_str("string"),
            "material_disclosure": _schema_str("boolean"),
            "limit_breach": _schema_str("boolean"),
            "extra": _schema_str("object", "Any additional fields"),
        },
        required=["summary", "confidence"],
    ),
    "submit_action_plan": _tool_decl(
        "submit_action_plan",
        "Terminal: submit the final action plan.",
        {
            "plan_id": _schema_str("string"),
            "ticker": _schema_str("string"),
            "steps": _schema_str("array", "List of step objects"),
            "confidence": _schema_str("number"),
            "impact_usd": _schema_str("number"),
            "rationale": _schema_str("string"),
            "contradictions": _schema_str("array"),
            "needs_approval": _schema_str("boolean"),
        },
        required=["ticker", "steps", "confidence", "rationale"],
    ),
}


def gemini_tool_declarations(allowed: frozenset[str]) -> list[dict]:
    """Return Gemini function_declarations list for the allowed tool names."""
    return [_ALL_DECLARATIONS[n] for n in sorted(allowed) if n in _ALL_DECLARATIONS]


def _exec_get_baseline(args: dict) -> dict:
    from core.memory import get_baseline
    ticker = (args.get("ticker") or "").upper()
    return {"ticker": ticker, "baseline": get_baseline(ticker)}


def _exec_get_recent_lessons(args: dict) -> dict:
    from core.memory import get_recent_lessons
    ticker = args.get("ticker")
    limit = int(args.get("limit") or 5)
    if ticker:
        lessons = get_recent_lessons(ticker.upper(), limit=limit)
    else:
        lessons = get_recent_lessons(limit=limit)
    return {"lessons": lessons}


def _exec_get_price_bars(args: dict) -> dict:
    from agents.market_investigator import MarketInvestigator
    ticker = (args.get("ticker") or "UNKNOWN").upper()
    inv = MarketInvestigator({})
    raw = inv._fetch_market_data(ticker)
    tech = inv._compute_technicals(raw)
    return {"ticker": ticker, "bar_count": len(raw.get("bars", [])), "technicals": tech, "error": raw.get("error")}


def _exec_get_peer_returns(args: dict) -> dict:
    from agents.market_investigator import MarketInvestigator
    ticker = (args.get("ticker") or "UNKNOWN").upper()
    result = MarketInvestigator({}).investigate_ticker(ticker, anomaly_id=0)
    return {"ticker": ticker, "peer_comparison": result.get("peer_comparison", {})}


def _exec_get_news_headlines(args: dict) -> dict:
    from agents.sentiment_investigator import SentimentInvestigator
    ticker = (args.get("ticker") or "UNKNOWN").upper()
    headlines = SentimentInvestigator({})._fetch_headlines(ticker)
    return {"ticker": ticker, "headlines": headlines[:10]}


def _exec_get_position_and_var(args: dict) -> dict:
    from agents.risk_investigator import RiskInvestigator
    ticker = (args.get("ticker") or "UNKNOWN").upper()
    inv = RiskInvestigator({})
    position = inv._get_position(ticker)
    anomaly = {"ticker": ticker, "severity": "watch", "signal_types": []}
    metrics = inv._compute_risk_metrics(ticker, anomaly, position)
    return {"ticker": ticker, "position": position, "risk_metrics": metrics}


def _exec_get_recent_filings(args: dict) -> dict:
    from agents.document_investigator import DocumentInvestigator
    ticker = (args.get("ticker") or "UNKNOWN").upper()
    filings = DocumentInvestigator({})._fetch_recent_filings(ticker)
    return {"ticker": ticker, "filings": filings[:10]}


_HANDLERS: dict[str, Callable[[dict], Any]] = {
    "get_baseline": _exec_get_baseline,
    "get_recent_lessons": _exec_get_recent_lessons,
    "get_price_bars": _exec_get_price_bars,
    "get_peer_returns": _exec_get_peer_returns,
    "get_news_headlines": _exec_get_news_headlines,
    "get_position_and_var": _exec_get_position_and_var,
    "get_recent_filings": _exec_get_recent_filings,
}


def execute_tool(name: str, args: dict) -> Any:
    """Run a tool by name; terminal tools return parsed payload dict."""
    if name == "submit_findings":
        return _normalize_findings(args)
    if name == "submit_action_plan":
        return _normalize_plan(args)

    handler = _HANDLERS.get(name)
    if not handler:
        return {"error": f"Unknown tool: {name}"}
    try:
        result = handler(args)
        return result
    except Exception as exc:
        logger.warning("Tool %s failed: %s", name, exc)
        return {"error": str(exc)}


def _normalize_findings(args: dict) -> dict:
    out = dict(args)
    extra = out.pop("extra", None)
    if isinstance(extra, dict):
        out.update(extra)
    out["confidence"] = float(out.get("confidence", 0.6))
    return out


def _normalize_plan(args: dict) -> dict:
    out = dict(args)
    out["confidence"] = float(out.get("confidence", 0.7))
    out["impact_usd"] = float(out.get("impact_usd", 0))
    out["contradictions"] = out.get("contradictions") or []
    out["steps"] = out.get("steps") or []
    return out


def tool_result_json(result: Any) -> str:
    return json.dumps(result, default=str)[:8000]
