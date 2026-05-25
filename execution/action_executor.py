"""
execution/action_executor.py — Dispatches plan steps to the correct MCP clients
and records every execution in the DB + audit trail.

Action type mapping
-------------------
  "journal_entry" -> NotionMCPClient.create_page()
  "slack_alert"   -> SlackMCPClient.post_message()
  "github_issue"  -> GitHubMCPClient.create_issue()
  "paper_trade"   -> PaperBroker.trim_position()
  "log_quality"   -> local audit log only (no external call)
"""

import json
import logging
import uuid
from datetime import datetime, timezone
from typing import Any, Optional

from core.database import get_db
from core.audit import log_action
from execution.mcp_clients.notion import NotionMCPClient
from execution.mcp_clients.slack import SlackMCPClient
from execution.mcp_clients.github import GitHubMCPClient
from execution.paper_broker import PaperBroker

logger = logging.getLogger(__name__)

# Severity mapping used when posting Slack alerts
_SEVERITY_MAP = {
    "critical": "critical",
    "high": "error",
    "medium": "warning",
    "low": "info",
    "info": "info",
}


class ActionExecutor:
    """Executes a plan produced by the planner agent.

    Each step in plan['steps'] is dispatched to the appropriate backend
    (Notion, Slack, GitHub, PaperBroker) based on its ``action_type`` field.
    Every executed action is written to the ``actions`` table and the
    append-only ``audit_log``.
    """

    def __init__(self) -> None:
        self.notion = NotionMCPClient()
        self.slack = SlackMCPClient()
        self.github = GitHubMCPClient()
        self.paper_broker = PaperBroker()
        logger.info("ActionExecutor initialised with all MCP clients and PaperBroker")

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def execute_plan(self, plan: dict, anomaly: dict) -> list[dict]:
        """Execute every step in *plan* that was triggered by *anomaly*.

        Parameters
        ----------
        plan:    Dict produced by the planner agent.  Expected keys:
                 ``id`` (plan DB id), ``steps`` (list of step dicts).
        anomaly: Dict with at minimum ``id`` and ``ticker`` keys.

        Returns
        -------
        List of receipt dicts — one per executed step.
        """
        plan_id = plan.get("id")
        anomaly_id = anomaly.get("id")
        ticker = anomaly.get("ticker", "UNKNOWN")
        steps = plan.get("steps", [])

        logger.info(
            "Executing plan %s for anomaly %s (%s) — %d step(s)",
            plan_id, anomaly_id, ticker, len(steps),
        )

        receipts: list[dict] = []

        for idx, step in enumerate(steps):
            action_type = step.get("action_type", "")
            step_id = str(uuid.uuid4())

            self._write_trace_event(
                anomaly_id=anomaly_id,
                agent_name="ActionExecutor",
                event_type="thought",
                content=f"Dispatching step {idx+1}/{len(steps)}: {action_type}",
            )

            # Write pending action row before execution
            db_action_id = self._insert_action(
                plan_id=plan_id,
                action_type=action_type,
                step=step,
                status="running",
            )

            receipt: dict = {}
            try:
                receipt = self._dispatch(
                    action_type=action_type,
                    step=step,
                    ticker=ticker,
                    anomaly=anomaly,
                )
                receipt["action_type"] = action_type
                receipt["step_index"] = idx
                receipt["db_action_id"] = db_action_id
                receipt["ok"] = True

                self._update_action_status(db_action_id, "done", receipt)
                log_action(
                    action_id=step_id,
                    trigger_signal=None,
                    trigger_anomaly=str(anomaly_id) if anomaly_id else None,
                    description=(
                        f"[{action_type}] step {idx+1} for {ticker} — "
                        f"receipt={json.dumps(receipt, default=str)[:200]}"
                    ),
                )
                self._write_trace_event(
                    anomaly_id=anomaly_id,
                    agent_name="ActionExecutor",
                    event_type="observation",
                    content=f"Step {idx+1} succeeded: {json.dumps(receipt, default=str)[:200]}",
                )

            except Exception as exc:
                receipt = {
                    "action_type": action_type,
                    "step_index": idx,
                    "db_action_id": db_action_id,
                    "ok": False,
                    "error": str(exc),
                }
                self._update_action_status(db_action_id, "failed", receipt)
                log_action(
                    action_id=step_id,
                    trigger_signal=None,
                    trigger_anomaly=str(anomaly_id) if anomaly_id else None,
                    description=f"[{action_type}] step {idx+1} FAILED for {ticker}: {exc}",
                )
                logger.error(
                    "Step %d (%s) failed for %s: %s",
                    idx + 1, action_type, ticker, exc, exc_info=True,
                )

            receipts.append(receipt)

        logger.info(
            "Plan %s complete — %d/%d steps succeeded",
            plan_id,
            sum(1 for r in receipts if r.get("ok")),
            len(receipts),
        )
        return receipts

    def verify_action(self, action_type: str, receipt: dict) -> bool:
        """Verify that an executed action actually landed in the relevant DB table.

        Parameters
        ----------
        action_type: One of the supported action types.
        receipt:     The dict returned by ``execute_plan`` for that step.

        Returns
        -------
        True if the record exists in the backing SQLite table, False otherwise.
        """
        conn = get_db()

        try:
            if action_type == "journal_entry":
                page_id = receipt.get("page_id")
                if page_id is None:
                    return False
                row = conn.execute(
                    "SELECT id FROM notion_pages WHERE id = ?", (page_id,)
                ).fetchone()
                return row is not None

            elif action_type == "slack_alert":
                message_id = receipt.get("message_id")
                if message_id is None:
                    return False
                row = conn.execute(
                    "SELECT id FROM slack_messages WHERE id = ?", (message_id,)
                ).fetchone()
                return row is not None

            elif action_type == "github_issue":
                issue_id = receipt.get("issue_id")
                if issue_id is None:
                    return False
                row = conn.execute(
                    "SELECT id FROM github_issues WHERE id = ?", (issue_id,)
                ).fetchone()
                return row is not None

            elif action_type == "paper_trade":
                trade_id = receipt.get("trade_id")
                if trade_id is None:
                    return False
                row = conn.execute(
                    "SELECT id FROM paper_trades WHERE id = ?", (trade_id,)
                ).fetchone()
                return row is not None

            elif action_type == "log_quality":
                # Quality logs go to audit_log; no separate verification needed
                return receipt.get("ok", False)

            else:
                logger.warning("verify_action: unknown action_type '%s'", action_type)
                return False

        except Exception as exc:
            logger.error("verify_action failed for %s: %s", action_type, exc)
            return False

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    def _dispatch(
        self, action_type: str, step: dict, ticker: str, anomaly: dict
    ) -> dict:
        """Route a single step to the appropriate backend."""

        if action_type == "journal_entry":
            title = step.get("title", f"Guardian Journal — {ticker}")
            content = step.get("content", step.get("description", ""))
            tags = step.get("tags", [ticker, "portfolio-guardian"])
            return self.notion.create_page(
                ticker=ticker,
                title=title,
                content=content,
                tags=tags,
            )

        elif action_type == "slack_alert":
            channel = step.get("channel", "#portfolio-alerts")
            message = step.get("message", step.get("description", ""))
            severity_raw = step.get("severity") or anomaly.get("severity") or "info"
            if not isinstance(severity_raw, str):
                severity_raw = str(severity_raw)
            severity = _SEVERITY_MAP.get(severity_raw.lower(), "info")
            return self.slack.post_message(
                channel=channel,
                message=message,
                ticker=ticker,
                severity=severity,
            )

        elif action_type == "github_issue":
            title = step.get("title", f"[Guardian] Anomaly detected: {ticker}")
            body = step.get("body", step.get("description", ""))
            labels = step.get("labels", ["portfolio-guardian", "anomaly"])
            return self.github.create_issue(
                title=title,
                body=body,
                labels=labels,
                ticker=ticker,
            )

        elif action_type == "paper_trade":
            pct = float(step.get("trim_pct", step.get("pct", 10.0)))
            reason = step.get("reason", step.get("description", ""))
            return self.paper_broker.trim_position(
                ticker=ticker,
                pct=pct,
                reason=reason,
            )

        elif action_type == "log_quality":
            description = step.get("description", "Quality gate logged")
            logger.info("[QualityLog] %s | %s", ticker, description)
            return {
                "logged": True,
                "description": description,
                "ticker": ticker,
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }

        else:
            raise ValueError(f"Unknown action_type: {action_type!r}")

    def _insert_action(
        self, plan_id: Optional[int], action_type: str, step: dict, status: str
    ) -> int:
        conn = get_db()
        cur = conn.execute(
            """
            INSERT INTO actions (plan_id, action_type, tool_name, args_json, status)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                plan_id,
                action_type,
                action_type,
                json.dumps(step, default=str),
                status,
            ),
        )
        conn.commit()
        return cur.lastrowid

    def _update_action_status(
        self, db_action_id: int, status: str, receipt: dict
    ) -> None:
        conn = get_db()
        completed_at = datetime.now(timezone.utc).isoformat()
        conn.execute(
            """
            UPDATE actions
               SET status = ?, receipt_json = ?, completed_at = ?
             WHERE id = ?
            """,
            (status, json.dumps(receipt, default=str), completed_at, db_action_id),
        )
        conn.commit()

    def _write_trace_event(
        self,
        anomaly_id: Optional[int],
        agent_name: str,
        event_type: str,
        content: str,
    ) -> None:
        if anomaly_id is None:
            return
        conn = get_db()
        conn.execute(
            """
            INSERT INTO trace_events (anomaly_id, agent_name, event_type, content)
            VALUES (?, ?, ?, ?)
            """,
            (anomaly_id, agent_name, event_type, content),
        )
        conn.commit()
