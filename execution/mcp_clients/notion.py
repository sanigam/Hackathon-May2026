"""
execution/mcp_clients/notion.py — Mock Notion MCP client backed by SQLite.

Emulates creating and listing Notion pages without requiring a real Notion
workspace. All data is stored locally so the rest of the system can work
in the absence of API credentials.
"""

import json
import logging
from datetime import datetime, timezone
from typing import Optional

from core.database import get_db

logger = logging.getLogger(__name__)


class NotionMCPClient:
    """Mock Notion client that persists 'pages' to SQLite."""

    def __init__(self) -> None:
        self._init_table()
        logger.info("[NotionMCP] Client initialised (local SQLite mode)")

    # ------------------------------------------------------------------
    # Schema
    # ------------------------------------------------------------------

    def _init_table(self) -> None:
        conn = get_db()
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS notion_pages (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                ticker     TEXT,
                title      TEXT NOT NULL,
                content    TEXT NOT NULL,
                tags       TEXT NOT NULL DEFAULT '[]',
                created_at TEXT NOT NULL DEFAULT (datetime('now')),
                page_url   TEXT
            );
            CREATE INDEX IF NOT EXISTS idx_notion_ticker ON notion_pages(ticker);
            """
        )
        conn.commit()
        logger.debug("[NotionMCP] notion_pages table ready")

    # ------------------------------------------------------------------
    # API
    # ------------------------------------------------------------------

    def create_page(
        self,
        ticker: str,
        title: str,
        content: str,
        tags: Optional[list] = None,
    ) -> dict:
        """Insert a journal page into notion_pages and return a receipt.

        Mimics a real Notion MCP `create_page` call.
        """
        tags = tags or []
        tags_json = json.dumps(tags)
        created_at = datetime.now(timezone.utc).isoformat()

        conn = get_db()
        cur = conn.execute(
            """
            INSERT INTO notion_pages (ticker, title, content, tags, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (ticker, title, content, tags_json, created_at),
        )
        page_id = cur.lastrowid
        page_url = f"local://notion/{page_id}"

        conn.execute(
            "UPDATE notion_pages SET page_url = ? WHERE id = ?",
            (page_url, page_id),
        )
        conn.commit()

        receipt = {
            "page_id": page_id,
            "url": page_url,
            "created_at": created_at,
            "success": True,
        }
        logger.info(
            "[NotionMCP] create_page | ticker=%s title=%r id=%d url=%s",
            ticker, title, page_id, page_url,
        )
        return receipt

    def list_pages(self, ticker: Optional[str] = None) -> list:
        """Return all pages, optionally filtered by ticker."""
        conn = get_db()
        if ticker:
            rows = conn.execute(
                "SELECT * FROM notion_pages WHERE ticker = ? ORDER BY id DESC",
                (ticker,),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM notion_pages ORDER BY id DESC"
            ).fetchall()

        pages = []
        for row in rows:
            page = dict(row)
            try:
                page["tags"] = json.loads(page.get("tags") or "[]")
            except (json.JSONDecodeError, TypeError):
                page["tags"] = []
            pages.append(page)

        logger.debug("[NotionMCP] list_pages | ticker=%s count=%d", ticker, len(pages))
        return pages
