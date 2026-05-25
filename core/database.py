"""
core/database.py — SQLite database access and schema initialisation.
Uses WAL mode for better concurrent read/write performance.
All agents share this single SQLite file for coordination.
"""

import sqlite3
import logging
import os
import threading
from pathlib import Path

logger = logging.getLogger(__name__)

_DB_PATH = os.environ.get(
    "PORTFOLIO_GUARDIAN_DB",
    str(Path(__file__).parent.parent / "data" / "portfolio_guardian.db"),
)
_DB_PATH = os.path.abspath(_DB_PATH)

_local = threading.local()


def get_db() -> sqlite3.Connection:
    """Return a thread-local SQLite connection with WAL mode and row factory enabled."""
    if not hasattr(_local, "conn") or _local.conn is None:
        Path(_DB_PATH).parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(_DB_PATH, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        _local.conn = conn
        logger.debug("Opened SQLite connection to %s", _DB_PATH)
    return _local.conn


def init_db() -> None:
    """Create all tables if they do not already exist."""
    conn = get_db()
    cur = conn.cursor()

    cur.executescript(
        """
        -- ---------------------------------------------------------------
        -- signals: raw market / sentiment / doc signals from providers
        -- ---------------------------------------------------------------
        CREATE TABLE IF NOT EXISTS signals (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            ticker      TEXT    NOT NULL,
            signal_type TEXT    NOT NULL,
            value       REAL,
            timestamp   TEXT    NOT NULL DEFAULT (datetime('now')),
            raw_data    TEXT
        );
        CREATE INDEX IF NOT EXISTS idx_signals_ticker_ts
            ON signals(ticker, timestamp);

        -- ---------------------------------------------------------------
        -- anomalies: detected anomaly sessions
        -- ---------------------------------------------------------------
        CREATE TABLE IF NOT EXISTS anomalies (
            id           INTEGER PRIMARY KEY AUTOINCREMENT,
            ticker       TEXT NOT NULL,
            severity     TEXT NOT NULL,
            signal_types TEXT NOT NULL,
            status       TEXT NOT NULL DEFAULT 'open'
                             CHECK(status IN ('open', 'closed')),
            detected_at  TEXT NOT NULL DEFAULT (datetime('now')),
            closed_at    TEXT,
            session_id   TEXT
        );
        CREATE INDEX IF NOT EXISTS idx_anomalies_ticker  ON anomalies(ticker);
        CREATE INDEX IF NOT EXISTS idx_anomalies_status  ON anomalies(status);

        -- ---------------------------------------------------------------
        -- plans: investigation / action plans from the planner agent
        -- ---------------------------------------------------------------
        CREATE TABLE IF NOT EXISTS plans (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            anomaly_id      INTEGER NOT NULL REFERENCES anomalies(id),
            steps_json      TEXT NOT NULL,
            confidence      REAL NOT NULL,
            impact_usd      REAL NOT NULL,
            rationale       TEXT,
            contradictions  TEXT,
            created_at      TEXT NOT NULL DEFAULT (datetime('now'))
        );
        CREATE INDEX IF NOT EXISTS idx_plans_anomaly ON plans(anomaly_id);

        -- ---------------------------------------------------------------
        -- actions: individual tool calls / trades executed under a plan
        -- ---------------------------------------------------------------
        CREATE TABLE IF NOT EXISTS actions (
            id           INTEGER PRIMARY KEY AUTOINCREMENT,
            plan_id      INTEGER NOT NULL REFERENCES plans(id),
            action_type  TEXT NOT NULL,
            tool_name    TEXT,
            args_json    TEXT,
            status       TEXT NOT NULL DEFAULT 'pending'
                             CHECK(status IN ('pending','running','done','failed')),
            receipt_json TEXT,
            created_at   TEXT NOT NULL DEFAULT (datetime('now')),
            completed_at TEXT
        );
        CREATE INDEX IF NOT EXISTS idx_actions_plan   ON actions(plan_id);
        CREATE INDEX IF NOT EXISTS idx_actions_status ON actions(status);

        -- ---------------------------------------------------------------
        -- memory: per-ticker lessons and baseline updates
        -- ---------------------------------------------------------------
        CREATE TABLE IF NOT EXISTS memory (
            id                    INTEGER PRIMARY KEY AUTOINCREMENT,
            ticker                TEXT NOT NULL,
            event_type            TEXT NOT NULL,
            lesson                TEXT NOT NULL,
            baseline_updates_json TEXT,
            created_at            TEXT NOT NULL DEFAULT (datetime('now'))
        );
        CREATE INDEX IF NOT EXISTS idx_memory_ticker ON memory(ticker);

        -- ---------------------------------------------------------------
        -- audit_log: append-only record of every triggered action
        -- ---------------------------------------------------------------
        CREATE TABLE IF NOT EXISTS audit_log (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            action_id       INTEGER,
            trigger_signal  TEXT,
            trigger_anomaly INTEGER,
            description     TEXT NOT NULL,
            timestamp       TEXT NOT NULL DEFAULT (datetime('now'))
        );
        CREATE INDEX IF NOT EXISTS idx_audit_action ON audit_log(action_id);

        -- ---------------------------------------------------------------
        -- recovery: error recovery attempts by component
        -- ---------------------------------------------------------------
        CREATE TABLE IF NOT EXISTS recovery (
            id             INTEGER PRIMARY KEY AUTOINCREMENT,
            component      TEXT NOT NULL,
            error          TEXT NOT NULL,
            strategy_used  TEXT NOT NULL,
            succeeded      INTEGER NOT NULL DEFAULT 0,
            created_at     TEXT NOT NULL DEFAULT (datetime('now'))
        );

        -- ---------------------------------------------------------------
        -- trace_events: fine-grained ReAct loop traces per anomaly
        -- ---------------------------------------------------------------
        CREATE TABLE IF NOT EXISTS trace_events (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            anomaly_id  INTEGER NOT NULL REFERENCES anomalies(id),
            agent_name  TEXT NOT NULL,
            event_type  TEXT NOT NULL
                            CHECK(event_type IN ('thought','tool_call','observation','decision')),
            content     TEXT NOT NULL,
            timestamp   TEXT NOT NULL DEFAULT (datetime('now'))
        );
        CREATE INDEX IF NOT EXISTS idx_trace_anomaly ON trace_events(anomaly_id);
        """
    )
    conn.commit()
    logger.info("Database initialised at %s", _DB_PATH)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    init_db()
    print(f"Database ready at {_DB_PATH}")
