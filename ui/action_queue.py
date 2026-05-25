"""
ui/action_queue.py — Human-in-the-loop action approval panel.

render_action_queue(db_conn, orchestrator):
  • Queries pending_approvals table for status='pending'.
  • Shows Ticker, severity, plan steps, confidence, impact, rationale.
  • APPROVE / REJECT buttons per plan.
  • Shows last 10 completed actions with receipts.
  • Renders local:// receipts as expandable detail sections.
"""

import json
import logging
from datetime import datetime

import streamlit as st

logger = logging.getLogger(__name__)

_SEVERITY_COLOURS = {
    "act": "#ff4b4b",
    "watch": "#ffa726",
    "info": "#66bb6a",
    "critical": "#ff1744",
    "high": "#ff4b4b",
    "elevated": "#ffa726",
    "moderate": "#42a5f5",
    "low": "#66bb6a",
}

_ACTION_ICONS = {
    "paper_trade": "💰",
    "slack_alert": "💬",
    "github_issue": "🐙",
    "journal_entry": "📓",
    "log_quality": "📋",
    "trim_position": "✂️",
    "notify": "🔔",
    "monitor": "👀",
    "log_only": "📋",
    "save_lesson": "🧠",
}


def render_action_queue(db_conn, orchestrator) -> None:
    """Render the action approval queue and completed actions log."""
    st.subheader("✅ Action Queue")

    pending = _fetch_pending_approvals(db_conn)
    completed = _fetch_completed_actions(db_conn, limit=10)

    # Pending count badge
    if pending:
        st.warning(f"⚠️ {len(pending)} plan(s) awaiting human approval")
    else:
        st.success("No pending approvals — queue is clear")

    st.markdown("---")

    # ── Pending approvals ──────────────────────────────────────────────────────
    if pending:
        st.markdown("### Pending Approvals")
        for approval in pending:
            _render_approval_card(approval, orchestrator)

    # ── Completed actions ──────────────────────────────────────────────────────
    st.markdown("### Completed Actions (Last 10)")
    if completed:
        for action in completed:
            _render_completed_action(action)
    else:
        st.info("No completed actions yet.")


def _render_approval_card(approval: dict, orchestrator) -> None:
    """Render a single pending approval card with APPROVE / REJECT buttons."""
    plan_id = approval.get("plan_id", "unknown")
    ticker = approval.get("ticker", "UNKNOWN")
    plan = approval.get("plan") or {}
    created_at = approval.get("created_at", "")

    severity = plan.get("severity", "watch")
    confidence = float(plan.get("confidence", 0.5))
    impact_usd = float(plan.get("impact_usd", 0.0))
    rationale = plan.get("rationale", "No rationale provided.")
    steps = plan.get("steps", [])
    contradictions = plan.get("contradictions", [])

    colour = _SEVERITY_COLOURS.get(severity, "#90a4ae")

    # Format creation time
    try:
        ts_dt = datetime.fromisoformat(created_at.replace("Z", ""))
        ts_display = ts_dt.strftime("%Y-%m-%d %H:%M:%S UTC")
    except Exception:
        ts_display = created_at

    with st.container():
        st.markdown(
            f"""
            <div style="border-left: 4px solid {colour}; padding: 12px;
                        background: #1e1e2e; border-radius: 4px; margin-bottom: 8px;">
                <strong style="color:{colour}; font-size:1.1rem;">{ticker}</strong>
                &nbsp;&nbsp;
                <code style="background:{colour}33; color:{colour}; padding:2px 6px; border-radius:3px;">
                    {severity.upper()}
                </code>
                &nbsp;&nbsp;
                <span style="color:#90a4ae; font-size:0.85rem;">{ts_display}</span>
            </div>
            """,
            unsafe_allow_html=True,
        )

        metric_col1, metric_col2, metric_col3 = st.columns(3)
        with metric_col1:
            st.metric("Confidence", f"{confidence:.0%}")
        with metric_col2:
            st.metric("Est. Impact", f"${impact_usd:,.0f}")
        with metric_col3:
            st.metric("Steps", len(steps))

        # Rationale
        st.markdown(f"**Rationale:** {rationale}")

        # Contradictions warning
        if contradictions:
            st.warning(
                "⚠️ Contradictions detected: " + "; ".join(str(c) for c in contradictions)
            )

        # Plan steps
        with st.expander(f"View {len(steps)} plan step(s)", expanded=False):
            for i, step in enumerate(steps):
                action = step.get("action") or step.get("action_type", "unknown")
                icon = _ACTION_ICONS.get(action, "•")
                reason = (
                    step.get("reason")
                    or step.get("message")
                    or step.get("description")
                    or step.get("lesson")
                    or ""
                )
                st.markdown(
                    f"{i+1}. {icon} **{action}** "
                    + (f"— {reason[:100]}" if reason else "")
                )

        # Approve / Reject buttons
        btn_col1, btn_col2, btn_col3 = st.columns([1, 1, 3])
        with btn_col1:
            if st.button(
                "✅ Approve",
                key=f"approve_{plan_id}",
                type="primary",
            ):
                with st.spinner(f"Executing plan for {ticker}..."):
                    success = orchestrator.approve_action(plan_id)
                if success:
                    st.success(f"Plan {plan_id} approved and executed!")
                    st.rerun()
                else:
                    st.error(f"Approval/execution failed for plan {plan_id}")

        with btn_col2:
            if st.button(
                "❌ Reject",
                key=f"reject_{plan_id}",
                type="secondary",
            ):
                success = orchestrator.reject_action(plan_id)
                if success:
                    st.info(f"Plan {plan_id} rejected.")
                    st.rerun()
                else:
                    st.error(f"Rejection failed for plan {plan_id}")

        st.markdown("---")


def _render_completed_action(action: dict) -> None:
    """Render a single completed action row with receipt expander."""
    action_type = action.get("action_type", "unknown")
    status = action.get("status", "unknown")
    completed_at = action.get("completed_at", "")
    receipt_json = action.get("receipt_json", "{}")

    icon = _ACTION_ICONS.get(action_type, "•")
    status_icon = "✅" if status == "done" else "❌"

    try:
        ts_dt = datetime.fromisoformat(completed_at.replace("Z", ""))
        ts_display = ts_dt.strftime("%H:%M:%S")
    except Exception:
        ts_display = completed_at[-8:] if len(completed_at) >= 8 else completed_at

    receipt = {}
    try:
        receipt = json.loads(receipt_json) if receipt_json else {}
    except Exception:
        receipt = {"raw": receipt_json}

    # Check for local:// receipts
    local_receipts = _extract_local_receipts(receipt)

    col1, col2 = st.columns([4, 1])
    with col1:
        label = f"{status_icon} {icon} {action_type} @ {ts_display}"
        with st.expander(label, expanded=False):
            if local_receipts:
                st.markdown("**Local Receipts:**")
                for scheme, content in local_receipts.items():
                    st.markdown(f"🔗 `{scheme}`")
                    st.json(content)

            if receipt and not local_receipts:
                st.json(receipt)
            elif not receipt:
                st.caption("No receipt data available.")

    with col2:
        ticker = receipt.get("ticker", action.get("ticker", ""))
        if ticker:
            st.caption(f"**{ticker}**")


def _extract_local_receipts(receipt: dict) -> dict:
    """Extract any local:// scheme receipts from a receipt dict."""
    local = {}
    for key, value in receipt.items():
        if isinstance(key, str) and key.startswith("local://"):
            local[key] = value
        elif isinstance(value, str) and value.startswith("local://"):
            local[value] = {"url": value}
        elif isinstance(value, dict) and value.get("url", "").startswith("local://"):
            local[value["url"]] = value
    return local


def _fetch_pending_approvals(db_conn) -> list[dict]:
    """Query pending_approvals for status='pending'."""
    try:
        rows = db_conn.execute(
            """
            SELECT id, plan_id, anomaly_id, ticker, plan_json, created_at, status
            FROM pending_approvals
            WHERE status = 'pending'
            ORDER BY created_at DESC
            """
        ).fetchall()
        result = []
        for row in rows:
            entry = dict(row)
            try:
                entry["plan"] = json.loads(entry.get("plan_json", "{}"))
            except Exception:
                entry["plan"] = {}
            result.append(entry)
        return result
    except Exception as exc:
        logger.warning("Pending approvals fetch failed: %s", exc)
        return []


def _fetch_completed_actions(db_conn, limit: int = 10) -> list[dict]:
    """Fetch last N completed/failed actions."""
    try:
        rows = db_conn.execute(
            """
            SELECT id, plan_id, action_type, tool_name, status, receipt_json, completed_at
            FROM actions
            WHERE status IN ('done', 'failed')
            ORDER BY id DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
        return [dict(r) for r in rows]
    except Exception as exc:
        logger.warning("Completed actions fetch failed: %s", exc)
        return []
