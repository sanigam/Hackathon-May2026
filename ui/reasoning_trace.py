"""
ui/reasoning_trace.py — Reasoning trace viewer for agent thought chains.

render_reasoning_trace(db_conn):
  • Fetches last 100 trace_events from DB in chronological order.
  • Formats each as: [HH:MM:SS] {emoji} {agent_name} — {content}
  • Shows "Last updated" timestamp.
  • Renders in a scrollable container.
"""

import logging
from datetime import datetime

import streamlit as st

logger = logging.getLogger(__name__)

_EVENT_EMOJIS = {
    "thought": "🧠",
    "tool_call": "🔧",
    "observation": "👁",
    "decision": "✅",
    # extras from the anomaly detector
    "cycle_start": "🔄",
    "signal_fired": "⚡",
    "signal_clear": "✓",
    "no_signals": "💤",
    "duplicate_suppressed": "🔕",
    "anomaly_raised": "🚨",
    "detector_error": "❌",
    "error": "❌",
}

_AGENT_COLOURS = {
    "AnomalyDetector": "#42a5f5",
    "MarketInvestigator": "#66bb6a",
    "SentimentInvestigator": "#ffa726",
    "RiskInvestigator": "#ef5350",
    "DocumentInvestigator": "#ab47bc",
    "DecisionAgent": "#26c6da",
    "ReflectionAgent": "#8d6e63",
    "ActionExecutor": "#78909c",
}


def render_reasoning_trace(db_conn) -> None:
    """Render the full reasoning trace panel."""
    st.subheader("🧠 Agent Reasoning Trace")

    now_str = datetime.utcnow().strftime("%H:%M:%S UTC")
    st.caption(f"Last updated: {now_str}")

    # Filter controls
    filter_col, agent_col, refresh_col = st.columns([2, 2, 1])
    with filter_col:
        event_filter = st.multiselect(
            "Filter by event type",
            options=["thought", "tool_call", "observation", "decision"],
            default=[],
            key="trace_event_filter",
            label_visibility="collapsed",
        )
    with agent_col:
        agent_filter = st.multiselect(
            "Filter by agent",
            options=list(_AGENT_COLOURS.keys()),
            default=[],
            key="trace_agent_filter",
            label_visibility="collapsed",
        )
    with refresh_col:
        limit = st.selectbox("Show", [50, 100, 200, 500], index=1,
                             key="trace_limit", label_visibility="collapsed")

    rows = _fetch_trace_events(db_conn, limit=limit)

    if not rows:
        st.info("No trace events yet. Run a detection cycle to see agent reasoning here.")
        return

    # Apply filters
    if event_filter:
        rows = [r for r in rows if r["event_type"] in event_filter]
    if agent_filter:
        rows = [r for r in rows if r["agent_name"] in agent_filter]

    if not rows:
        st.warning("No events match the current filters.")
        return

    # Stats bar
    stat_cols = st.columns(len(_AGENT_COLOURS))
    agent_counts: dict[str, int] = {}
    for row in rows:
        a = row.get("agent_name", "unknown")
        agent_counts[a] = agent_counts.get(a, 0) + 1

    for i, (agent, colour) in enumerate(_AGENT_COLOURS.items()):
        count = agent_counts.get(agent, 0)
        if count > 0 and i < len(stat_cols):
            with stat_cols[i]:
                st.markdown(
                    f"<span style='color:{colour}; font-size:0.75rem;'>"
                    f"{agent.replace('Investigator','').replace('Agent','')}: {count}"
                    f"</span>",
                    unsafe_allow_html=True,
                )

    st.markdown("---")

    # Render each event as formatted text
    lines = []
    for row in rows:
        ts_str = row.get("timestamp", "")
        try:
            ts_dt = datetime.fromisoformat(ts_str.replace("Z", ""))
            ts_display = ts_dt.strftime("%H:%M:%S")
        except Exception:
            ts_display = ts_str[-8:] if len(ts_str) >= 8 else ts_str

        event_type = row.get("event_type", "thought")
        emoji = _EVENT_EMOJIS.get(event_type, "•")
        agent_name = row.get("agent_name", "unknown")
        content = row.get("content", "")

        line = f"[{ts_display}] {emoji} {agent_name} — {content}"
        lines.append(line)

    trace_text = "\n".join(lines)
    st.text_area(
        label="Trace Events",
        value=trace_text,
        height=500,
        key="reasoning_trace_area",
        label_visibility="collapsed",
    )

    # Download button
    st.download_button(
        label="⬇ Download Trace",
        data=trace_text,
        file_name=f"trace_{datetime.utcnow().strftime('%Y%m%d_%H%M%S')}.txt",
        mime="text/plain",
        key="trace_download",
    )


def _fetch_trace_events(db_conn, limit: int = 100) -> list[dict]:
    """Fetch the last N trace events in chronological order."""
    try:
        rows = db_conn.execute(
            """
            SELECT id, anomaly_id, agent_name, event_type, content, timestamp
            FROM trace_events
            ORDER BY id DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
        # Reverse to get chronological order (oldest first)
        return [dict(r) for r in reversed(rows)]
    except Exception as exc:
        logger.warning("Trace event fetch failed: %s", exc)
        return []
