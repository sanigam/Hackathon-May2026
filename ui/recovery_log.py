"""
ui/recovery_log.py — Recovery events and circuit breaker status panel.

render_recovery_log(db_conn):
  • Shows last 50 recovery events formatted with icons.
  • Shows circuit breaker status (OPEN/CLOSED) for key providers.
  • Provides a "Force Reflect" button.
"""

import logging
from datetime import datetime

import streamlit as st

logger = logging.getLogger(__name__)

# Circuit breaker names to monitor
_BREAKER_NAMES = ["yfinance", "stooq", "sec_edgar", "rss_provider"]

# Icon mapping for recovery event formatting
_STRATEGY_ICONS = {
    "retry_with_backoff": "🔁",
    "circuit_break": "⚡",
    "escalate": "📢",
    "fallback": "🔁",
}

_SUCCESS_ICON = "✅"
_FAILURE_ICON = "⚠️"


def render_recovery_log(db_conn) -> None:
    """Render recovery log and circuit breaker status."""
    st.subheader("⚠️ Recovery Log")

    # Circuit breaker status panel
    _render_circuit_breakers()

    st.markdown("---")

    # Force Reflect button
    col1, col2 = st.columns([2, 4])
    with col1:
        if st.button("🔁 Force Reflect", key="force_reflect_btn", type="secondary"):
            _trigger_force_reflect()

    with col2:
        st.caption(
            "Manually triggers the ReflectionAgent to process recent cycles and update baselines."
        )

    st.markdown("---")

    # Recovery events table
    _render_recovery_events(db_conn)


def _render_circuit_breakers() -> None:
    """Show OPEN/CLOSED status for each tracked circuit breaker."""
    st.markdown("**Circuit Breaker Status**")
    cols = st.columns(len(_BREAKER_NAMES))

    try:
        from recovery.circuit_breaker import get_breaker
        has_breakers = True
    except ImportError:
        has_breakers = False

    for i, name in enumerate(_BREAKER_NAMES):
        with cols[i]:
            if has_breakers:
                try:
                    breaker = get_breaker(name)
                    state = getattr(breaker, "_state", "CLOSED").upper()
                    if state == "CLOSED":
                        st.success(f"**{name}**\n\n🟢 {state}")
                    elif state == "OPEN":
                        st.error(f"**{name}**\n\n🔴 {state}")
                    else:
                        st.warning(f"**{name}**\n\n🟡 {state}")
                except Exception as exc:
                    logger.debug("Circuit breaker '%s' not found: %s", name, exc)
                    st.info(f"**{name}**\n\n⚪ UNKNOWN")
            else:
                # Show green "CLOSED" as default when circuit_breaker module isn't available
                st.success(f"**{name}**\n\n🟢 CLOSED")


def _trigger_force_reflect() -> None:
    """Invoke the ReflectionAgent manually."""
    try:
        from agents.reflection_agent import ReflectionAgent
        import uuid
        agent = ReflectionAgent()
        session_id = f"manual_reflect::{uuid.uuid4()}"

        if hasattr(agent, "reflect_session"):
            result = agent.reflect_session(session_id)
            lessons = result.get("lessons", [])
        else:
            # Older reflect() signature
            result = agent.reflect(session_id)
            lessons = [str(result)] if isinstance(result, str) else []

        if lessons:
            st.success(f"Reflection complete: {len(lessons)} lesson(s) extracted.")
            for lesson in lessons[:5]:
                st.markdown(f"• {lesson}")
        else:
            st.info("Reflection complete — no new lessons.")

    except Exception as exc:
        st.error(f"Force reflect failed: {exc}")
        logger.error("Force reflect error: %s", exc)


def _render_recovery_events(db_conn) -> None:
    """Render last 50 recovery events as formatted text."""
    st.markdown("**Recent Recovery Events**")

    try:
        rows = db_conn.execute(
            """
            SELECT id, component, error, strategy_used, succeeded, created_at
            FROM recovery
            ORDER BY id DESC
            LIMIT 50
            """
        ).fetchall()
    except Exception as exc:
        st.error(f"Could not fetch recovery events: {exc}")
        logger.error("Recovery event fetch failed: %s", exc)
        return

    if not rows:
        st.info("No recovery events recorded. The system is running cleanly.")
        return

    # Summary metrics
    total = len(rows)
    successes = sum(1 for r in rows if r["succeeded"])
    failures = total - successes

    m1, m2, m3 = st.columns(3)
    with m1:
        st.metric("Total Events", total)
    with m2:
        st.metric("✅ Succeeded", successes)
    with m3:
        st.metric("❌ Failed", failures)

    st.markdown("---")

    # Format and display each event
    lines = []
    for row in rows:
        ts_str = row["created_at"] or ""
        try:
            ts_dt = datetime.fromisoformat(ts_str.replace("Z", ""))
            ts_display = ts_dt.strftime("%H:%M:%S")
        except Exception:
            ts_display = ts_str[-8:] if len(ts_str) >= 8 else ts_str

        component = row["component"] or "unknown"
        strategy = row["strategy_used"] or "unknown"
        succeeded = bool(row["succeeded"])

        strategy_icon = _STRATEGY_ICONS.get(strategy, "🔧")
        result_icon = _SUCCESS_ICON if succeeded else _FAILURE_ICON

        # Truncate long error messages
        error_msg = (row["error"] or "")[:80]
        if len(row["error"] or "") > 80:
            error_msg += "…"

        line = (
            f"[{ts_display}] {result_icon if succeeded else _FAILURE_ICON} "
            f"{component} — {strategy_icon} {strategy} → "
            f"{'succeeded' if succeeded else 'failed'} | {error_msg}"
        )
        lines.append(line)

    recovery_text = "\n".join(lines)
    st.text_area(
        label="Recovery Events",
        value=recovery_text,
        height=400,
        key="recovery_log_area",
        label_visibility="collapsed",
    )

    # Download
    st.download_button(
        label="⬇ Download Recovery Log",
        data=recovery_text,
        file_name=f"recovery_{datetime.utcnow().strftime('%Y%m%d_%H%M%S')}.txt",
        mime="text/plain",
        key="recovery_download",
    )
