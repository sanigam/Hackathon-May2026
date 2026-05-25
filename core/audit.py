"""
core/audit.py — Write-only audit trail for all actions taken by the system.

Rules
-----
- audit_log rows are NEVER updated or deleted.
- Every action that touches the outside world (trade, notification, etc.)
  must be logged here before execution.
"""

import logging
from typing import Optional

from core.database import get_db

logger = logging.getLogger(__name__)


def log_action(
    action_id: str,
    trigger_signal: Optional[str],
    trigger_anomaly: Optional[str],
    description: str,
) -> None:
    """Insert an immutable audit record.

    Parameters
    ----------
    action_id:
        Unique identifier for this action (e.g. UUID from the execution layer).
    trigger_signal:
        The signal id that initiated this chain (may be None).
    trigger_anomaly:
        The anomaly id that triggered the plan (may be None).
    description:
        Human-readable description of what was done or attempted.
    """
    conn = get_db()
    conn.execute(
        """
        INSERT INTO audit_log (action_id, trigger_signal, trigger_anomaly, description)
        VALUES (?, ?, ?, ?)
        """,
        (
            action_id,
            str(trigger_signal) if trigger_signal is not None else None,
            str(trigger_anomaly) if trigger_anomaly is not None else None,
            description,
        ),
    )
    conn.commit()
    logger.info(
        "AUDIT | action=%s anomaly=%s signal=%s | %s",
        action_id,
        trigger_anomaly,
        trigger_signal,
        description,
    )


def get_audit_trail(limit: int = 100) -> list[dict]:
    """Return the most recent *limit* audit records as plain dicts."""
    conn = get_db()
    rows = conn.execute(
        """
        SELECT id, action_id, trigger_signal, trigger_anomaly, description, timestamp
        FROM audit_log
        ORDER BY id DESC LIMIT ?
        """,
        (limit,),
    ).fetchall()
    return [dict(r) for r in rows]


def get_action_chain(action_id: str) -> list[dict]:
    """Trace every audit record associated with *action_id*.

    Returns all rows that share the same action_id OR reference it as a
    trigger_signal or trigger_anomaly, sorted oldest-first.
    """
    conn = get_db()
    rows = conn.execute(
        """
        SELECT id, action_id, trigger_signal, trigger_anomaly, description, timestamp
        FROM audit_log
        WHERE CAST(action_id AS TEXT) = ?
           OR trigger_signal = ?
           OR CAST(trigger_anomaly AS TEXT) = ?
        ORDER BY id ASC
        """,
        (str(action_id), str(action_id), str(action_id)),
    ).fetchall()
    return [dict(r) for r in rows]
