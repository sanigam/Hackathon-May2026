"""
core/orchestrator.py — GuardianOrchestrator: the 10-step autonomous monitoring loop.

Steps
-----
1.  OBSERVE     — AnomalyDetector.run_detection_cycle()
2.  FILTER      — deduplicate anomalies via is_duplicate()
3.  TRIAGE      — classify each anomaly; skip "info" level
4.  INVESTIGATE — fan out 4 specialist agents in parallel (ThreadPoolExecutor)
5.  PLAN        — DecisionAgent.synthesize()
6.  APPROVE     — human-approval gate or auto-approve
7.  EXECUTE     — ActionExecutor.execute_plan()
8.  VERIFY      — ActionExecutor.verify_action()
9.  REFLECT     — ReflectionAgent.reflect()
10. RECOVER     — RecoveryController.handle_failure() for any exception

Hard limit: MAX_REACT_STEPS=8 (env-configurable) for any LLM reasoning loop.
"""

import asyncio
import json
import logging
import os
import time
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
from typing import Optional

import yaml

from core.database import get_db, init_db
from core.event_bus import bus
from core.memory import get_baseline, update_baseline
from core.audit import log_action
from agents.anomaly_detector import AnomalyDetector
from agents.market_investigator import MarketInvestigator
from agents.sentiment_investigator import SentimentInvestigator
from agents.risk_investigator import RiskInvestigator
from agents.document_investigator import DocumentInvestigator
from agents.decision_agent import DecisionAgent
from agents.orchestrator_agent import OrchestratorAgent
from agents.reflection_agent import ReflectionAgent
from execution.action_executor import ActionExecutor
from recovery.controller import RecoveryController

logger = logging.getLogger(__name__)

MAX_REACT_STEPS = int(os.environ.get("MAX_REACT_STEPS", "8"))
MAX_PARALLEL_AGENTS = int(os.environ.get("MAX_PARALLEL_AGENTS", "4"))

_MOCK_STREAM_PATH = (
    Path(__file__).parent.parent / "tests" / "fixtures" / "mock_stream.json"
)

# DB table for human-approval queue
_PENDING_APPROVALS_DDL = """
CREATE TABLE IF NOT EXISTS pending_approvals (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    plan_id     TEXT    NOT NULL,
    anomaly_id  INTEGER,
    ticker      TEXT    NOT NULL,
    plan_json   TEXT    NOT NULL,
    created_at  TEXT    NOT NULL DEFAULT (datetime('now')),
    status      TEXT    NOT NULL DEFAULT 'pending'
                    CHECK(status IN ('pending','approved','rejected'))
);
CREATE INDEX IF NOT EXISTS idx_pa_status ON pending_approvals(status);
CREATE INDEX IF NOT EXISTS idx_pa_ticker ON pending_approvals(ticker);
"""


class GuardianOrchestrator:
    """Autonomous portfolio monitoring orchestrator."""

    def __init__(self, policies: dict, mock_mode: bool = False) -> None:
        self.policies = policies
        self.mock_mode = mock_mode
        self.session_id = str(uuid.uuid4())
        self._scheduler = None
        self._running = False
        self._cycle_count = 0
        self._last_cycle_ts: Optional[str] = None
        self._last_error: Optional[str] = None

        # Load watchlist from policies
        self.watchlist: list[str] = [
            t.upper() for t in policies.get("watchlist", ["NVDA", "AAPL", "MSFT", "TSLA", "AMD"])
        ]

        # Initialise all agents
        self.anomaly_detector = AnomalyDetector(self.watchlist, policies)
        self.market_investigator = MarketInvestigator(policies)
        self.sentiment_investigator = SentimentInvestigator(policies)
        self.risk_investigator = RiskInvestigator(policies)
        self.document_investigator = DocumentInvestigator(policies)
        self.decision_agent = DecisionAgent(policies)
        self.orchestrator_agent = OrchestratorAgent(policies)
        self.reflection_agent = ReflectionAgent(policies)
        self.action_executor = ActionExecutor()
        self.recovery_controller = RecoveryController()

        # Ensure pending_approvals table exists
        conn = get_db()
        conn.executescript(_PENDING_APPROVALS_DDL)
        conn.commit()

        logger.info(
            "GuardianOrchestrator initialised  session=%s  watchlist=%s  mock=%s",
            self.session_id,
            self.watchlist,
            mock_mode,
        )

    # ─────────────────────────────────────────────────────────────────────────
    # Baseline initialisation
    # ─────────────────────────────────────────────────────────────────────────

    def initialize_baselines(self) -> None:
        """Pull 30-day history for each ticker and compute/store baselines."""
        logger.info("Initialising baselines for %d tickers...", len(self.watchlist))
        for ticker in self.watchlist:
            try:
                existing = get_baseline(ticker)
                if existing.get("initialized"):
                    logger.debug("Baseline already exists for %s — skipping", ticker)
                    continue
                self._compute_and_store_baseline(ticker)
            except Exception as exc:
                logger.warning("Baseline init failed for %s: %s", ticker, exc)
        logger.info("Baseline initialisation complete")

    def _compute_and_store_baseline(self, ticker: str) -> None:
        """Fetch 30d daily history and compute volatility / avg-volume baseline."""
        try:
            import yfinance as yf
            import numpy as np

            hist = yf.Ticker(ticker).history(period="30d", interval="1d")
            if hist.empty or len(hist) < 5:
                logger.warning("Not enough history for baseline: %s", ticker)
                return

            returns = hist["Close"].pct_change().dropna()
            volumes = hist["Volume"].dropna()

            baseline = {
                "initialized": True,
                "initialised_at": datetime.utcnow().isoformat(),
                "avg_daily_return": float(returns.mean()),
                "volatility_1d": float(returns.std()),
                "avg_volume": float(volumes.mean()),
                "avg_close_30d": float(hist["Close"].mean()),
                "pe_ratio": 0.0,  # updated dynamically
                "sentiment_24h_avg": 0.0,
            }

            try:
                info = yf.Ticker(ticker).info or {}
                pe = info.get("trailingPE") or info.get("forwardPE") or 0.0
                baseline["pe_ratio"] = float(pe)
            except Exception:
                pass

            update_baseline(ticker, baseline)
            logger.info("Baseline stored for %s: vol=%.4f", ticker, baseline["volatility_1d"])

        except ImportError:
            logger.warning("yfinance not available — skipping baseline for %s", ticker)
        except Exception as exc:
            logger.warning("Baseline computation failed for %s: %s", ticker, exc)

    # ─────────────────────────────────────────────────────────────────────────
    # Main 10-step cycle
    # ─────────────────────────────────────────────────────────────────────────

    def run_cycle(self) -> dict:
        """Execute the full 10-step autonomous monitoring loop once."""
        cycle_session = f"{self.session_id}::{self._cycle_count}"
        self._cycle_count += 1
        cycle_start = time.monotonic()
        errors: list[Exception] = []

        logger.info("=" * 60)
        logger.info("CYCLE %d START  session=%s", self._cycle_count, cycle_session)
        logger.info("=" * 60)

        bus.publish("cycle_complete", {
            "event": "cycle_start",
            "cycle": self._cycle_count,
            "session_id": cycle_session,
        })

        # Per-plan execution receipts; keyed by plan_id so REFLECT can pair
        # each plan with the steps that ran under it.
        receipts_by_plan: dict[str, list[dict]] = {}

        # ── STEP 1: OBSERVE ───────────────────────────────────────────────────
        anomalies: list[dict] = []
        try:
            logger.info("[1/10] OBSERVE")
            bus.publish("cycle_complete", {"step": "observe", "session_id": cycle_session})
            anomalies = self.anomaly_detector.run_detection_cycle(cycle_session)
            logger.info("OBSERVE: %d anomalies raw", len(anomalies))
        except Exception as exc:
            logger.error("OBSERVE failed: %s", exc)
            errors.append(exc)

        # ── STEP 2: FILTER (dedup) ────────────────────────────────────────────
        try:
            logger.info("[2/10] FILTER")
            seen_tickers: set[str] = set()
            filtered: list[dict] = []
            for a in anomalies:
                key = a.get("ticker", "")
                if key not in seen_tickers:
                    seen_tickers.add(key)
                    filtered.append(a)
                else:
                    logger.debug("FILTER: duplicate suppressed for %s", key)
            anomalies = filtered
            logger.info("FILTER: %d anomalies after dedup", len(anomalies))
        except Exception as exc:
            logger.error("FILTER failed: %s", exc)
            errors.append(exc)

        # ── STEP 3: TRIAGE ────────────────────────────────────────────────────
        try:
            logger.info("[3/10] TRIAGE")
            actionable: list[dict] = []
            for anomaly in anomalies:
                sev = anomaly.get("severity", "info")
                if sev == "info":
                    logger.debug("TRIAGE: skip info-level anomaly for %s", anomaly.get("ticker"))
                    continue
                actionable.append(anomaly)
            logger.info("TRIAGE: %d actionable anomalies (watch/act)", len(actionable))
        except Exception as exc:
            logger.error("TRIAGE failed: %s", exc)
            errors.append(exc)
            actionable = []

        # ── STEP 4: INVESTIGATE (parallel fan-out) ────────────────────────────
        plans: list[dict] = []
        try:
            logger.info("[4/10] INVESTIGATE — %d anomalies", len(actionable))
            bus.publish("cycle_complete", {
                "step": "investigate",
                "anomaly_count": len(actionable),
                "session_id": cycle_session,
            })

            for anomaly in actionable:
                brief = self.orchestrator_agent.brief_investigation(anomaly)
                logger.info(
                    "INVESTIGATE brief for %s: %s",
                    anomaly.get("ticker"),
                    (brief or "")[:120],
                )
                investigator_results = self._run_parallel_investigation(
                    anomaly, cycle_session, brief=brief
                )

                # ── STEP 5: PLAN ─────────────────────────────────────────────
                try:
                    logger.info("[5/10] PLAN for %s", anomaly.get("ticker"))
                    plan = self.decision_agent.synthesize(
                        anomaly, investigator_results, cycle_session, brief=brief
                    )
                    plans.append(plan)
                    logger.info(
                        "PLAN: ticker=%s confidence=%.2f impact=$%.0f needs_approval=%s",
                        plan.get("ticker"),
                        plan.get("confidence", 0),
                        plan.get("impact_usd", 0),
                        plan.get("needs_approval"),
                    )
                    bus.publish("action_proposed", {
                        "ticker": plan.get("ticker"),
                        "plan_id": plan.get("plan_id"),
                        "confidence": plan.get("confidence"),
                        "needs_approval": plan.get("needs_approval"),
                    })
                except Exception as exc:
                    logger.error("PLAN failed for %s: %s", anomaly.get("ticker"), exc)
                    errors.append(exc)

        except Exception as exc:
            logger.error("INVESTIGATE failed: %s", exc)
            errors.append(exc)

        # ── STEP 6: APPROVE ───────────────────────────────────────────────────
        approved_plans: list[dict] = []
        try:
            logger.info("[6/10] APPROVE — %d plans", len(plans))
            for plan in plans:
                if self.decision_agent.needs_human_approval(plan):
                    self._queue_for_approval(plan)
                    logger.info(
                        "APPROVE: plan %s queued for human review (ticker=%s)",
                        plan.get("plan_id"),
                        plan.get("ticker"),
                    )
                else:
                    approved_plans.append(plan)
                    logger.info(
                        "APPROVE: plan %s auto-approved (ticker=%s)",
                        plan.get("plan_id"),
                        plan.get("ticker"),
                    )
        except Exception as exc:
            logger.error("APPROVE failed: %s", exc)
            errors.append(exc)

        # ── STEP 7: EXECUTE ───────────────────────────────────────────────────
        try:
            logger.info("[7/10] EXECUTE — %d approved plans", len(approved_plans))
            for plan in approved_plans:
                ticker = plan.get("ticker", "")
                plan_id = plan.get("plan_id")
                anomaly = next(
                    (a for a in actionable if a.get("ticker") == ticker), {}
                )
                remapped_plan = self._remap_plan_for_executor(plan)
                try:
                    receipts = self.action_executor.execute_plan(remapped_plan, anomaly)
                    if plan_id:
                        receipts_by_plan.setdefault(plan_id, []).extend(receipts)
                    bus.publish("action_executed", {
                        "ticker": ticker,
                        "plan_id": plan_id,
                        "receipt_count": len(receipts),
                    })
                except Exception as exc:
                    logger.error("EXECUTE failed for %s: %s", ticker, exc)
                    errors.append(exc)
        except Exception as exc:
            logger.error("EXECUTE outer loop failed: %s", exc)
            errors.append(exc)

        # Flatten receipts for downstream steps that don't care about plan id.
        all_receipts: list[dict] = [r for rs in receipts_by_plan.values() for r in rs]

        # ── STEP 8: VERIFY ────────────────────────────────────────────────────
        try:
            logger.info("[8/10] VERIFY — %d receipts", len(all_receipts))
            for receipt in all_receipts:
                action_type = receipt.get("action_type", "")
                verified = self.action_executor.verify_action(action_type, receipt)
                if not verified:
                    logger.warning(
                        "VERIFY: action_type=%s db_action_id=%s — not verified",
                        action_type,
                        receipt.get("db_action_id"),
                    )
        except Exception as exc:
            logger.error("VERIFY failed: %s", exc)
            errors.append(exc)

        # ── STEP 9: REFLECT ───────────────────────────────────────────────────
        try:
            logger.info("[9/10] REFLECT")

            # Per-plan / per-ticker reflection: writes a lesson row keyed to the
            # ticker so future cycles benefit from this anomaly's outcome.
            for plan in plans:
                plan_id = plan.get("plan_id")
                ticker = plan.get("ticker", "UNKNOWN")
                anomaly_id = plan.get("anomaly_id") or plan.get("db_id") or 0
                action_results = receipts_by_plan.get(plan_id, []) if plan_id else []
                try:
                    self.reflection_agent.reflect(
                        ticker=ticker,
                        anomaly_id=anomaly_id,
                        action_results=action_results,
                        plan=plan,
                    )
                except Exception as exc:
                    logger.warning("Per-ticker reflect failed for %s: %s", ticker, exc)

            # Session-level reflection: writes SYSTEM-scoped lessons and updates
            # baselines for tickers that fired multiple anomalies in this cycle.
            try:
                reflection = self.reflection_agent.reflect_session(
                    cycle_session, completed_actions=all_receipts
                )
                logger.info(
                    "REFLECT: %d session lessons extracted",
                    len(reflection.get("lessons", [])) if isinstance(reflection, dict) else 0,
                )
            except Exception as exc:
                logger.warning("Session-level reflect failed: %s", exc)
        except Exception as exc:
            logger.error("REFLECT failed: %s", exc)
            errors.append(exc)

        # ── STEP 10: RECOVER ──────────────────────────────────────────────────
        if errors:
            try:
                logger.info("[10/10] RECOVER — %d error(s) to handle", len(errors))
                for exc in errors:
                    # We don't have the original failing callable here — pass an
                    # empty context so RecoveryController logs/escalates rather
                    # than "succeeding" against a no-op lambda.
                    self.recovery_controller.handle_failure(
                        component="orchestrator",
                        error=exc,
                        context={},
                    )
            except Exception as recover_exc:
                logger.error("RECOVER itself failed: %s", recover_exc)

        elapsed = time.monotonic() - cycle_start
        self._last_cycle_ts = datetime.utcnow().isoformat()
        self._last_error = str(errors[-1]) if errors else None

        summary = {
            "cycle": self._cycle_count,
            "session_id": cycle_session,
            "anomalies_detected": len(anomalies),
            "actionable": len(actionable),
            "plans_created": len(plans),
            "plans_executed": len(approved_plans),
            "receipts": len(all_receipts),
            "errors": len(errors),
            "elapsed_s": round(elapsed, 2),
            "timestamp": self._last_cycle_ts,
        }

        bus.publish("cycle_complete", {"event": "cycle_end", **summary})
        logger.info("CYCLE %d DONE in %.2fs | %s", self._cycle_count, elapsed, summary)
        return summary

    # ─────────────────────────────────────────────────────────────────────────
    # Parallel investigation fan-out
    # ─────────────────────────────────────────────────────────────────────────

    def _run_parallel_investigation(
        self, anomaly: dict, session_id: str, brief: str = ""
    ) -> list[dict]:
        """Run the 4 investigator agents in parallel and return their results."""
        investigators = [
            (self.market_investigator, "MarketInvestigator"),
            (self.sentiment_investigator, "SentimentInvestigator"),
            (self.risk_investigator, "RiskInvestigator"),
            (self.document_investigator, "DocumentInvestigator"),
        ]

        results: list[dict] = []
        with ThreadPoolExecutor(max_workers=MAX_PARALLEL_AGENTS) as pool:
            futures = {
                pool.submit(agent.investigate, anomaly, session_id, brief): name
                for agent, name in investigators
            }
            for future in as_completed(futures, timeout=30):
                name = futures[future]
                try:
                    result = future.result()
                    results.append(result)
                    logger.debug("Investigator %s finished for %s", name, anomaly.get("ticker"))
                except Exception as exc:
                    logger.warning("Investigator %s failed: %s", name, exc)
                    # Add a partial result so synthesis still proceeds
                    results.append({
                        "agent": name,
                        "ticker": anomaly.get("ticker"),
                        "findings": {"summary": f"{name} failed: {exc}", "confidence": 0.1},
                        "confidence": 0.1,
                        "error": str(exc),
                    })

        return results

    # ─────────────────────────────────────────────────────────────────────────
    # Mock cycle
    # ─────────────────────────────────────────────────────────────────────────

    def run_mock_cycle(self) -> dict:
        """Read mock_stream.json and simulate events instead of live APIs."""
        logger.info("Running MOCK cycle from %s", _MOCK_STREAM_PATH)

        try:
            with open(_MOCK_STREAM_PATH, "r") as f:
                events = json.load(f)
        except FileNotFoundError:
            logger.error("Mock stream file not found: %s", _MOCK_STREAM_PATH)
            return {"error": "mock_stream.json not found", "events_injected": 0}
        except json.JSONDecodeError as exc:
            logger.error("Mock stream JSON invalid: %s", exc)
            return {"error": str(exc), "events_injected": 0}

        mock_session = f"mock::{uuid.uuid4()}"
        injected_anomalies: list[dict] = []

        conn = get_db()

        for event in events:
            ticker = event.get("ticker", "UNKNOWN")
            event_type = event.get("type", "unknown")
            value = event.get("value", 0.0)
            timestamp = event.get("timestamp", datetime.utcnow().isoformat())
            raw_data = json.dumps(event)

            # Map event type to signal type
            sig_type_map = {
                "price_spike": "price",
                "volume_surge": "volume",
                "news_shock": "sentiment",
                "macro_shock": "macro",
                "sec_filing": "sec_filing",
            }
            sig_type = sig_type_map.get(event_type, "unknown")
            if event_type == "news_shock":
                value = event.get("sentiment", 0.5)

            try:
                conn.execute(
                    """
                    INSERT INTO signals (ticker, signal_type, value, timestamp, raw_data)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (ticker, sig_type, float(value) if value is not None else 0.0, timestamp, raw_data),
                )
            except Exception as exc:
                logger.debug("Signal insert skipped for %s: %s", ticker, exc)

            # Determine severity
            if event_type in ("price_spike", "macro_shock"):
                severity = "act" if abs(float(value or 0)) >= 3.0 else "watch"
            elif event_type in ("volume_surge", "news_shock"):
                severity = "watch"
            elif event_type == "sec_filing":
                severity = "watch"
            else:
                severity = "info"

            # Create anomaly record
            try:
                cur = conn.execute(
                    """
                    INSERT INTO anomalies (ticker, severity, signal_types, status, session_id)
                    VALUES (?, ?, ?, 'open', ?)
                    """,
                    (ticker, severity, json.dumps([event_type]), mock_session),
                )
                anomaly_id = cur.lastrowid
                injected_anomalies.append({
                    "id": anomaly_id,
                    "ticker": ticker,
                    "severity": severity,
                    "signal_types": [event_type],
                    "signals": [event],
                })
                bus.publish("anomaly_raised", {
                    "ticker": ticker,
                    "severity": severity,
                    "anomaly_id": anomaly_id,
                    "session_id": mock_session,
                    "mock": True,
                })
            except Exception as exc:
                logger.debug("Anomaly insert skipped for %s: %s", ticker, exc)

        conn.commit()
        logger.info("Mock cycle: injected %d signals and %d anomalies",
                    len(events), len(injected_anomalies))

        self._last_cycle_ts = datetime.utcnow().isoformat()
        return {
            "mock": True,
            "session_id": mock_session,
            "events_injected": len(events),
            "anomalies_created": len(injected_anomalies),
            "timestamp": self._last_cycle_ts,
        }

    # ─────────────────────────────────────────────────────────────────────────
    # Scheduler
    # ─────────────────────────────────────────────────────────────────────────

    def start_background_loop(self, tick_seconds: int = 60) -> None:
        """Start APScheduler to run run_cycle() every tick_seconds."""
        try:
            from apscheduler.schedulers.background import BackgroundScheduler
        except ImportError:
            logger.error("APScheduler not installed — background loop not started")
            return

        if self._scheduler is not None and self._scheduler.running:
            logger.warning("Scheduler already running")
            return

        self._scheduler = BackgroundScheduler(
            job_defaults={"coalesce": True, "max_instances": 1}
        )

        job_func = self.run_mock_cycle if self.mock_mode else self.run_cycle
        self._scheduler.add_job(
            func=job_func,
            trigger="interval",
            seconds=tick_seconds,
            id="guardian_cycle",
            name="Portfolio Guardian Cycle",
            replace_existing=True,
        )
        self._scheduler.start()
        self._running = True
        logger.info(
            "Background loop started — tick every %ds (mock=%s)",
            tick_seconds,
            self.mock_mode,
        )

    def stop(self) -> None:
        """Shut down the background scheduler."""
        if self._scheduler and self._scheduler.running:
            self._scheduler.shutdown(wait=False)
            self._running = False
            logger.info("Scheduler stopped")

    # ─────────────────────────────────────────────────────────────────────────
    # Human approval queue
    # ─────────────────────────────────────────────────────────────────────────

    def get_pending_approvals(self) -> list[dict]:
        """Return all plans awaiting human approval."""
        conn = get_db()
        rows = conn.execute(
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
                entry["plan"] = json.loads(entry["plan_json"])
            except (json.JSONDecodeError, KeyError):
                entry["plan"] = {}
            result.append(entry)
        return result

    def approve_action(self, plan_id: str) -> bool:
        """Mark a pending approval as approved and execute the plan."""
        conn = get_db()
        row = conn.execute(
            "SELECT * FROM pending_approvals WHERE plan_id = ? AND status = 'pending'",
            (plan_id,),
        ).fetchone()
        if not row:
            logger.warning("approve_action: no pending approval found for plan_id=%s", plan_id)
            return False

        conn.execute(
            "UPDATE pending_approvals SET status = 'approved' WHERE plan_id = ?",
            (plan_id,),
        )
        conn.commit()

        # Re-execute the plan
        try:
            plan = json.loads(row["plan_json"])
            anomaly = {"id": row["anomaly_id"], "ticker": row["ticker"]}
            remapped = self._remap_plan_for_executor(plan)
            receipts = self.action_executor.execute_plan(remapped, anomaly)
            logger.info(
                "Approved plan %s executed — %d receipts", plan_id, len(receipts)
            )
            bus.publish("action_executed", {
                "plan_id": plan_id,
                "ticker": row["ticker"],
                "approved_by": "human",
                "receipt_count": len(receipts),
            })
            return True
        except Exception as exc:
            logger.error("approve_action execution failed: %s", exc)
            return False

    def reject_action(self, plan_id: str) -> bool:
        """Mark a pending approval as rejected."""
        conn = get_db()
        result = conn.execute(
            "UPDATE pending_approvals SET status = 'rejected' WHERE plan_id = ? AND status = 'pending'",
            (plan_id,),
        )
        conn.commit()
        if result.rowcount > 0:
            logger.info("Plan %s rejected by human", plan_id)
            bus.publish("action_proposed", {
                "plan_id": plan_id,
                "event": "rejected_by_human",
            })
            return True
        return False

    # ─────────────────────────────────────────────────────────────────────────
    # Private helpers
    # ─────────────────────────────────────────────────────────────────────────

    def _queue_for_approval(self, plan: dict) -> None:
        """Insert a plan into the pending_approvals table."""
        conn = get_db()
        conn.execute(
            """
            INSERT INTO pending_approvals (plan_id, anomaly_id, ticker, plan_json)
            VALUES (?, ?, ?, ?)
            """,
            (
                plan.get("plan_id", str(uuid.uuid4())),
                plan.get("anomaly_id"),
                plan.get("ticker", "UNKNOWN"),
                json.dumps(plan, default=str),
            ),
        )
        conn.commit()
        logger.info(
            "Plan %s queued for human approval (ticker=%s)",
            plan.get("plan_id"),
            plan.get("ticker"),
        )

    def _remap_plan_for_executor(self, plan: dict) -> dict:
        """Remap plan steps from orchestrator format to ActionExecutor format.

        ActionExecutor expects ``action_type`` on each step and uses ``id`` as plan key.
        The decision agent uses ``action`` field names like "trim_position", "notify", etc.
        This method translates between the two.
        """
        action_map = {
            "trim_position": "paper_trade",
            "notify": "slack_alert",
            "monitor": "log_quality",
            "log_only": "log_quality",
            "save_lesson": "log_quality",
        }

        remapped_steps = []
        for step in plan.get("steps", []):
            action = step.get("action", "log_quality")
            mapped = action_map.get(action, "log_quality")
            new_step = dict(step)
            new_step["action_type"] = mapped

            # Field normalisation
            if mapped == "paper_trade":
                new_step["trim_pct"] = step.get("pct", 10.0)
            elif mapped == "slack_alert":
                new_step["channel"] = step.get("channel", "#portfolio-alerts")
                new_step["message"] = step.get("message", "Portfolio Guardian alert")
                new_step["severity"] = plan.get("severity", "info")
            elif mapped == "log_quality":
                new_step["description"] = step.get("reason") or step.get("lesson") or "Logged"

            remapped_steps.append(new_step)

        return {
            "id": plan.get("db_id"),
            "plan_id": plan.get("plan_id"),
            "steps": remapped_steps,
        }

    @property
    def is_running(self) -> bool:
        """True if the background scheduler is active."""
        return self._running and (
            self._scheduler is not None and self._scheduler.running
        )

    @property
    def status(self) -> dict:
        """Return a dict summarising orchestrator state for the UI."""
        return {
            "session_id": self.session_id,
            "mock_mode": self.mock_mode,
            "running": self.is_running,
            "cycle_count": self._cycle_count,
            "last_cycle_ts": self._last_cycle_ts,
            "last_error": self._last_error,
            "watchlist": self.watchlist,
        }


def load_policies(path: Optional[str] = None) -> dict:
    """Load policies.yaml from the project root or a custom path."""
    if path is None:
        path = str(Path(__file__).parent.parent / "policies.yaml")
    with open(path, "r") as f:
        return yaml.safe_load(f) or {}
