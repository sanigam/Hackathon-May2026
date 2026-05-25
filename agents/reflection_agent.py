"""
agents/reflection_agent.py — Post-cycle reflection and lesson extraction.

Reviews completed actions, outcomes, and updates per-ticker baselines in
memory. Produces one-line lessons for future cycles.

The primary entry-point matches the spec:
    reflect(ticker, anomaly_id, action_results, plan) -> str

A secondary session-level helper is also provided for bulk reflection:
    reflect_session(session_id, completed_actions) -> dict
"""

import json
import logging
import os
from datetime import datetime, timedelta
from typing import Optional

from core.database import get_db
from core.event_bus import bus
from core.memory import save_lesson, get_recent_lessons, update_baseline

logger = logging.getLogger(__name__)


class ReflectionAgent:
    """Reflects on completed cycles to extract lessons and update baselines."""

    def __init__(self, policies: Optional[dict] = None) -> None:
        self.policies = policies or {}
        from llm.router import has_llm
        self.has_llm = has_llm()
        logger.info("ReflectionAgent initialised (llm=%s)", self.has_llm)

    # ── primary API (spec) ────────────────────────────────────────────────────

    def reflect(
        self,
        ticker: str,
        anomaly_id: int,
        action_results: list[dict],
        plan: dict,
    ) -> str:
        """Synthesise a one-line lesson from this cycle and persist it.

        Parameters
        ----------
        ticker         : The ticker symbol that was investigated.
        anomaly_id     : DB anomaly row this cycle belongs to.
        action_results : List of execution receipts (one per plan step).
        plan           : The DecisionAgent plan dict.

        Returns
        -------
        A short lesson string (≤ 20 words when LLM is available).
        """
        logger.info("ReflectionAgent: reflecting on %s  anomaly_id=%d",
                    ticker, anomaly_id)
        self._trace(anomaly_id, "thought", ticker,
                    "Beginning per-ticker reflection on completed cycle")

        if self.has_llm:
            lesson = self._llm_lesson(ticker, anomaly_id, action_results, plan)
        else:
            lesson = self._rule_lesson(ticker, action_results, plan)

        # Derive baseline updates from plan data
        baseline_updates = self._extract_baseline_updates(ticker, plan, action_results)
        event_type = f"cycle_{plan.get('confidence', 0):.0%}_confidence"

        save_lesson(
            ticker=ticker,
            event_type=event_type,
            lesson=lesson,
            baseline_updates=baseline_updates if baseline_updates else None,
        )

        self._trace(anomaly_id, "decision", ticker, f"Lesson recorded: {lesson}")
        bus.publish("agent_thought", {
            "agent": "ReflectionAgent",
            "ticker": ticker,
            "anomaly_id": anomaly_id,
            "lesson": lesson,
        })

        logger.info("Lesson for %s: %s", ticker, lesson)
        return lesson

    def get_lessons(self, ticker: Optional[str] = None, limit: int = 10) -> list[str]:
        """Retrieve recent lessons from the DB memory table.

        Parameters
        ----------
        ticker : Optional filter by ticker symbol.
        limit  : Maximum number of lessons to return (default 10).
        """
        return get_recent_lessons(ticker=ticker, limit=limit)

    # ── session-level helper ──────────────────────────────────────────────────

    def reflect_session(
        self,
        session_id: str,
        completed_actions: Optional[list] = None,
    ) -> dict:
        """Bulk session-level reflection (complementary to per-ticker reflect()).

        Saves system-level lessons under ticker='SYSTEM' and updates
        per-ticker baselines for any ticker that appeared multiple times.
        """
        logger.info("ReflectionAgent: session reflection  session=%s", session_id)

        recent_anomalies = self._get_recent_anomalies(session_id)
        recent_actions = completed_actions or self._get_recent_actions()

        if self.has_llm and (recent_anomalies or recent_actions):
            reflection = self._llm_reflect(session_id, recent_anomalies, recent_actions)
        else:
            reflection = self._rule_reflect(session_id, recent_anomalies, recent_actions)

        self._save_session_lessons(reflection)
        return reflection

    # ── lesson generators ─────────────────────────────────────────────────────

    def _rule_lesson(
        self,
        ticker: str,
        action_results: list[dict],
        plan: dict,
    ) -> str:
        confidence = float(plan.get("confidence", 0.5))
        contradictions = plan.get("contradictions", [])
        steps = plan.get("steps", [])
        executed_count = sum(1 for r in action_results if r.get("status") == "done")
        failed_count = sum(1 for r in action_results if r.get("status") == "failed")

        parts = [f"{ticker} cycle:"]
        parts.append(f"conf={confidence:.0%}")
        if contradictions:
            parts.append(f"{len(contradictions)} contradiction(s)")
        if failed_count:
            parts.append(f"{failed_count}/{len(steps)} steps failed")
        elif executed_count:
            parts.append(f"{executed_count} step(s) executed")
        else:
            parts.append("no steps executed")

        if confidence >= 0.85 and not contradictions:
            parts.append("— signal patterns reliable")
        elif confidence < 0.6:
            parts.append("— collect more data before acting")
        elif contradictions:
            parts.append("— human review warranted")

        return " ".join(parts)

    def _llm_lesson(
        self,
        ticker: str,
        anomaly_id: int,
        action_results: list[dict],
        plan: dict,
    ) -> str:
        """Use LLM to distil a one-line lesson."""
        from llm.router import call_llm
        try:
            action_summary = [
                {
                    "action": r.get("action") or r.get("action_type", "unknown"),
                    "status": r.get("status", "unknown"),
                    "detail": r.get("detail", ""),
                }
                for r in (action_results or [])[:8]
            ]

            from prompts import (
                SYSTEM_PROMPT_REFLECTION_LESSON,
                build_reflection_lesson_goal,
            )

            prompt = build_reflection_lesson_goal(ticker, plan, action_results)
            prompt += (
                f"\n\nSteps attempted: {len(plan.get('steps', []))}\n"
                f"Action results:\n{json.dumps(action_summary, indent=2)}"
            )

            text = call_llm(
                prompt, max_tokens=80, system_prompt=SYSTEM_PROMPT_REFLECTION_LESSON
            )
            if not text:
                return self._rule_lesson(ticker, action_results, plan)
            lesson = text.strip().rstrip(".")
            lesson = lesson.split("\n")[0].strip()
            return lesson or self._rule_lesson(ticker, action_results, plan)

        except Exception as exc:
            logger.warning("LLM lesson generation failed for %s: %s", ticker, exc)
            return self._rule_lesson(ticker, action_results, plan)

    # ── session-level helpers ─────────────────────────────────────────────────

    def _get_recent_anomalies(self, session_id: str) -> list[dict]:
        try:
            conn = get_db()
            rows = conn.execute(
                """
                SELECT id, ticker, severity, signal_types, status, detected_at
                FROM anomalies
                WHERE session_id = ?
                ORDER BY id DESC LIMIT 20
                """,
                (session_id,),
            ).fetchall()
            return [dict(r) for r in rows]
        except Exception as exc:
            logger.warning("Could not fetch anomalies for reflection: %s", exc)
            return []

    def _get_recent_actions(self) -> list[dict]:
        try:
            conn = get_db()
            since = (datetime.utcnow() - timedelta(minutes=10)).isoformat()
            rows = conn.execute(
                """
                SELECT id, plan_id, action_type, tool_name, status, receipt_json, completed_at
                FROM actions
                WHERE status IN ('done', 'failed') AND completed_at >= ?
                ORDER BY id DESC LIMIT 20
                """,
                (since,),
            ).fetchall()
            return [dict(r) for r in rows]
        except Exception as exc:
            logger.warning("Could not fetch actions for reflection: %s", exc)
            return []

    def _rule_reflect(
        self,
        session_id: str,
        anomalies: list[dict],
        actions: list[dict],
    ) -> dict:
        lessons = []
        baseline_updates_by_ticker: dict[str, dict] = {}

        act_count = sum(1 for a in anomalies if a.get("severity") == "act")
        failed_actions = sum(1 for a in actions if a.get("status") == "failed")

        if act_count > 3:
            lessons.append(
                f"High-severity cycle: {act_count} act-level anomalies — "
                "consider tightening position limits."
            )
        if failed_actions:
            lessons.append(
                f"{failed_actions} action(s) failed — "
                "check connectivity and executor logs."
            )

        ticker_anomalies: dict[str, list] = {}
        for anomaly in anomalies:
            t = anomaly.get("ticker", "UNKNOWN")
            ticker_anomalies.setdefault(t, []).append(anomaly)

        for t, t_anoms in ticker_anomalies.items():
            if len(t_anoms) >= 2:
                lessons.append(
                    f"{t}: {len(t_anoms)} anomalies detected — elevated regime possible."
                )
                baseline_updates_by_ticker[t] = {
                    "recent_anomaly_count": len(t_anoms),
                    "last_reflection_ts": datetime.utcnow().isoformat(),
                }

        if not lessons:
            lessons.append("Cycle completed normally. No significant patterns to flag.")

        return {
            "session_id": session_id,
            "anomaly_count": len(anomalies),
            "action_count": len(actions),
            "failed_action_count": failed_actions,
            "lessons": lessons,
            "baseline_updates": baseline_updates_by_ticker,
            "reflected_at": datetime.utcnow().isoformat(),
        }

    def _llm_reflect(
        self,
        session_id: str,
        anomalies: list[dict],
        actions: list[dict],
    ) -> dict:
        from llm.router import call_llm, parse_json_response
        try:
            anomaly_summary = json.dumps(
                [{"ticker": a.get("ticker"), "severity": a.get("severity"),
                  "signal_types": a.get("signal_types")} for a in anomalies[:10]],
                indent=2,
            )
            action_summary = json.dumps(
                [{"action_type": a.get("action_type"), "status": a.get("status")}
                 for a in actions[:10]],
                indent=2,
            )

            from prompts import (
                SYSTEM_PROMPT_REFLECTION_SESSION,
                build_reflection_session_goal,
            )

            cycle_summary = (
                f"Session: {session_id}\n\n"
                f"Anomalies detected:\n{anomaly_summary}\n\n"
                f"Actions executed:\n{action_summary}"
            )
            prompt = build_reflection_session_goal(cycle_summary)

            text = call_llm(
                prompt, max_tokens=512, system_prompt=SYSTEM_PROMPT_REFLECTION_SESSION
            )
            if not text:
                return self._rule_reflect(session_id, anomalies, actions)
            result = parse_json_response(text)
            if not result:
                return self._rule_reflect(session_id, anomalies, actions)
            result["reflected_at"] = datetime.utcnow().isoformat()
            return result
        except Exception as exc:
            logger.warning("LLM reflection failed: %s", exc)
            return self._rule_reflect(session_id, anomalies, actions)

    def _save_session_lessons(self, reflection: dict) -> None:
        try:
            for lesson in reflection.get("lessons", []):
                save_lesson(ticker="SYSTEM", event_type="reflection", lesson=lesson)
            for t, updates in reflection.get("baseline_updates", {}).items():
                update_baseline(t, updates)
        except Exception as exc:
            logger.warning("Could not save session lessons: %s", exc)

    # ── baseline extraction ───────────────────────────────────────────────────

    @staticmethod
    def _extract_baseline_updates(
        ticker: str,
        plan: dict,
        action_results: list[dict],
    ) -> dict:
        updates: dict = {
            "last_cycle_ts": datetime.utcnow().isoformat(),
            "last_confidence": plan.get("confidence"),
            "last_impact_usd": plan.get("impact_usd"),
        }
        executed = sum(1 for r in (action_results or []) if r.get("status") == "done")
        total = max(len(action_results or []), 1)
        updates["last_execution_rate"] = round(executed / total, 3)
        updates["last_needed_approval"] = plan.get("needs_approval", True)
        return updates

    # ── trace ─────────────────────────────────────────────────────────────────

    @staticmethod
    def _trace(
        anomaly_id: int,
        event_type: str,
        ticker: str,
        content: str,
    ) -> None:
        valid = {"thought", "tool_call", "observation", "decision"}
        db_et = event_type if event_type in valid else "thought"
        try:
            conn = get_db()
            conn.execute(
                """
                INSERT INTO trace_events (anomaly_id, agent_name, event_type, content)
                VALUES (?, 'ReflectionAgent', ?, ?)
                """,
                (anomaly_id, db_et, f"[{ticker}] {content}"),
            )
            conn.commit()
        except Exception as exc:
            logger.debug("Trace write failed: %s", exc)
        try:
            bus.publish("agent_thought", {
                "agent": "ReflectionAgent",
                "ticker": ticker,
                "event_type": event_type,
                "detail": content,
            })
        except Exception:
            pass
