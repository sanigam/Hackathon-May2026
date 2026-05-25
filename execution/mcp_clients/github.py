"""
execution/mcp_clients/github.py — Mock GitHub MCP client backed by SQLite.

Emulates creating and listing GitHub issues without requiring a real
repository or personal access token. Issues are persisted locally so
the rest of the system can operate in offline/demo mode.
"""

import json
import logging
from datetime import datetime, timezone
from typing import Optional

from core.database import get_db

logger = logging.getLogger(__name__)


class GitHubMCPClient:
    """Mock GitHub client that persists issues to SQLite."""

    def __init__(self) -> None:
        self._init_table()
        logger.info("[GitHubMCP] Client initialised (local SQLite mode)")

    # ------------------------------------------------------------------
    # Schema
    # ------------------------------------------------------------------

    def _init_table(self) -> None:
        conn = get_db()
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS github_issues (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                title      TEXT NOT NULL,
                body       TEXT NOT NULL,
                labels     TEXT NOT NULL DEFAULT '[]',
                ticker     TEXT,
                status     TEXT NOT NULL DEFAULT 'open'
                               CHECK(status IN ('open','closed')),
                created_at TEXT NOT NULL DEFAULT (datetime('now')),
                issue_url  TEXT
            );
            CREATE INDEX IF NOT EXISTS idx_gh_ticker ON github_issues(ticker);
            CREATE INDEX IF NOT EXISTS idx_gh_status ON github_issues(status);
            """
        )
        conn.commit()
        logger.debug("[GitHubMCP] github_issues table ready")

    # ------------------------------------------------------------------
    # API
    # ------------------------------------------------------------------

    def create_issue(
        self,
        title: str,
        body: str,
        labels: Optional[list] = None,
        ticker: Optional[str] = None,
    ) -> dict:
        """Insert a GitHub issue into github_issues and return a receipt.

        Mimics a real GitHub MCP `create_issue` call.
        """
        labels = labels or []
        labels_json = json.dumps(labels)
        created_at = datetime.now(timezone.utc).isoformat()

        conn = get_db()
        cur = conn.execute(
            """
            INSERT INTO github_issues (title, body, labels, ticker, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (title, body, labels_json, ticker, created_at),
        )
        issue_id = cur.lastrowid
        issue_url = f"local://github/{issue_id}"

        conn.execute(
            "UPDATE github_issues SET issue_url = ? WHERE id = ?",
            (issue_url, issue_id),
        )
        conn.commit()

        receipt = {
            "issue_id": issue_id,
            "url": issue_url,
            "created_at": created_at,
            "success": True,
        }
        logger.info(
            "[GitHubMCP] create_issue | ticker=%s title=%r id=%d url=%s",
            ticker, title, issue_id, issue_url,
        )
        return receipt

    def list_issues(
        self,
        ticker: Optional[str] = None,
        status: str = "open",
    ) -> list:
        """Return issues, optionally filtered by ticker and/or status."""
        conn = get_db()
        params: list = [status]
        where_clauses = ["status = ?"]

        if ticker:
            where_clauses.append("ticker = ?")
            params.append(ticker)

        where_sql = " AND ".join(where_clauses)
        rows = conn.execute(
            f"SELECT * FROM github_issues WHERE {where_sql} ORDER BY id DESC",
            params,
        ).fetchall()

        issues = []
        for row in rows:
            issue = dict(row)
            try:
                issue["labels"] = json.loads(issue.get("labels") or "[]")
            except (json.JSONDecodeError, TypeError):
                issue["labels"] = []
            issues.append(issue)

        logger.debug(
            "[GitHubMCP] list_issues | ticker=%s status=%s count=%d",
            ticker, status, len(issues),
        )
        return issues
