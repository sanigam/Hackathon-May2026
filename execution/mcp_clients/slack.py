"""
execution/mcp_clients/slack.py — Mock Slack MCP client backed by SQLite.

Emulates posting messages to Slack channels without requiring a real
workspace or bot token. Messages are stored locally for inspection and
audit purposes.
"""

import logging
from datetime import datetime, timezone
from typing import Optional

from core.database import get_db

logger = logging.getLogger(__name__)


class SlackMCPClient:
    """Mock Slack client that persists messages to SQLite."""

    def __init__(self) -> None:
        self._init_table()
        logger.info("[SlackMCP] Client initialised (local SQLite mode)")

    # ------------------------------------------------------------------
    # Schema
    # ------------------------------------------------------------------

    def _init_table(self) -> None:
        conn = get_db()
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS slack_messages (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                channel     TEXT NOT NULL,
                message     TEXT NOT NULL,
                ticker      TEXT,
                severity    TEXT NOT NULL DEFAULT 'info',
                created_at  TEXT NOT NULL DEFAULT (datetime('now')),
                message_url TEXT
            );
            CREATE INDEX IF NOT EXISTS idx_slack_channel  ON slack_messages(channel);
            CREATE INDEX IF NOT EXISTS idx_slack_ticker   ON slack_messages(ticker);
            CREATE INDEX IF NOT EXISTS idx_slack_severity ON slack_messages(severity);
            """
        )
        conn.commit()
        logger.debug("[SlackMCP] slack_messages table ready")

    # ------------------------------------------------------------------
    # API
    # ------------------------------------------------------------------

    def post_message(
        self,
        channel: str,
        message: str,
        ticker: str,
        severity: str = "info",
    ) -> dict:
        """Insert a Slack message into slack_messages and return a receipt.

        Mimics a real Slack MCP `chat.postMessage` call.

        Parameters
        ----------
        channel:  Slack channel name, e.g. "#portfolio-alerts".
        message:  Plain-text message body.
        ticker:   Related equity ticker (may be empty string).
        severity: One of: debug, info, warning, error, critical.
        """
        created_at = datetime.now(timezone.utc).isoformat()

        conn = get_db()
        cur = conn.execute(
            """
            INSERT INTO slack_messages (channel, message, ticker, severity, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (channel, message, ticker, severity, created_at),
        )
        message_id = cur.lastrowid
        message_url = f"local://slack/{message_id}"

        conn.execute(
            "UPDATE slack_messages SET message_url = ? WHERE id = ?",
            (message_url, message_id),
        )
        conn.commit()

        receipt = {
            "message_id": message_id,
            "url": message_url,
            "created_at": created_at,
            "success": True,
        }
        logger.info(
            "[SlackMCP] post_message | channel=%s ticker=%s severity=%s id=%d",
            channel, ticker, severity, message_id,
        )
        return receipt

    def get_recent(
        self,
        channel: Optional[str] = None,
        limit: int = 20,
    ) -> list:
        """Return up to *limit* recent messages, optionally filtered by channel."""
        conn = get_db()
        if channel:
            rows = conn.execute(
                """
                SELECT * FROM slack_messages
                WHERE channel = ?
                ORDER BY id DESC LIMIT ?
                """,
                (channel, limit),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM slack_messages ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()

        messages = [dict(row) for row in rows]
        logger.debug(
            "[SlackMCP] get_recent | channel=%s count=%d", channel, len(messages)
        )
        return messages
