"""
core/memory.py — Persistent memory / learning system backed by SQLite.

The `memory` table stores per-ticker baselines and lessons learned from
each detection cycle so agents can adapt over time.
"""

import json
import logging
from typing import Optional

from core.database import get_db

logger = logging.getLogger(__name__)


def get_baseline(ticker: str) -> dict:
    """Return the most recent baseline dict for *ticker*, or {} if none exists."""
    conn = get_db()
    row = conn.execute(
        """
        SELECT baseline_updates_json FROM memory
        WHERE ticker = ? AND baseline_updates_json IS NOT NULL
        ORDER BY id DESC LIMIT 1
        """,
        (ticker,),
    ).fetchone()
    if row and row["baseline_updates_json"]:
        try:
            return json.loads(row["baseline_updates_json"])
        except json.JSONDecodeError:
            logger.warning("Corrupted baseline JSON for %s", ticker)
    return {}


def update_baseline(ticker: str, new_data: dict) -> None:
    """Upsert the baseline for *ticker* by merging with the existing data."""
    current = get_baseline(ticker)
    merged = {**current, **new_data}
    conn = get_db()
    conn.execute(
        """
        INSERT INTO memory (ticker, event_type, lesson, baseline_updates_json)
        VALUES (?, 'baseline_update', 'Baseline refreshed', ?)
        """,
        (ticker, json.dumps(merged)),
    )
    conn.commit()
    logger.info("Baseline updated for %s", ticker)


def save_lesson(
    ticker: str,
    event_type: str,
    lesson: str,
    baseline_updates: Optional[dict] = None,
) -> None:
    """Persist a lesson (and optional baseline delta) for *ticker*."""
    conn = get_db()
    conn.execute(
        """
        INSERT INTO memory (ticker, event_type, lesson, baseline_updates_json)
        VALUES (?, ?, ?, ?)
        """,
        (
            ticker,
            event_type,
            lesson,
            json.dumps(baseline_updates) if baseline_updates else None,
        ),
    )
    conn.commit()
    logger.info("Lesson saved for %s: %s", ticker, lesson)

    if baseline_updates:
        update_baseline(ticker, baseline_updates)


def get_recent_lessons(ticker: Optional[str] = None, limit: int = 10) -> list[str]:
    """Return up to *limit* recent lesson strings, optionally filtered by *ticker*."""
    conn = get_db()
    if ticker:
        rows = conn.execute(
            """
            SELECT lesson FROM memory
            WHERE ticker = ? AND lesson IS NOT NULL AND lesson != ''
            ORDER BY id DESC LIMIT ?
            """,
            (ticker, limit),
        ).fetchall()
    else:
        rows = conn.execute(
            """
            SELECT lesson FROM memory
            WHERE lesson IS NOT NULL AND lesson != ''
            ORDER BY id DESC LIMIT ?
            """,
            (limit,),
        ).fetchall()
    return [r["lesson"] for r in rows if r["lesson"]]


def get_all_baselines() -> dict:
    """Return {ticker: baseline_dict} for every ticker that has a baseline."""
    conn = get_db()
    # Use a subquery to get the latest baseline row per ticker
    rows = conn.execute(
        """
        SELECT m.ticker, m.baseline_updates_json
        FROM memory m
        INNER JOIN (
            SELECT ticker, MAX(id) AS max_id
            FROM memory
            WHERE baseline_updates_json IS NOT NULL
            GROUP BY ticker
        ) latest ON m.ticker = latest.ticker AND m.id = latest.max_id
        ORDER BY m.ticker
        """
    ).fetchall()
    result: dict = {}
    for row in rows:
        try:
            result[row["ticker"]] = json.loads(row["baseline_updates_json"])
        except (json.JSONDecodeError, TypeError):
            result[row["ticker"]] = {}
    return result
