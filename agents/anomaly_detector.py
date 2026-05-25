"""
agents/anomaly_detector.py — AnomalyDetector

Runs 7 signal types against every ticker in the watchlist, triages each
anomaly, and persists results to SQLite via core.database.

Signal types
------------
1. price_spike        — latest return > 3× 20-day volatility baseline
2. volume_surge       — volume > 3× 20-day average
3. premarkt_gap       — open > 2% from prior close
4. news_shock         — sentiment shifted > 0.3 from 24-h baseline
5. sec_filing         — new 8-K in last 24 hours (EDGAR ATOM feed)
6. macro_shock        — VIX > 25 or VIX up 20%+ in 1 day
7. fundamental_drift  — P/E ratio 10%+ from stored baseline
"""

import json
import logging
import datetime
import urllib.parse
import urllib.request
from typing import Optional

import yfinance as yf

# Use defusedxml to harden the EDGAR ATOM parser against XXE / billion-laughs.
try:
    from defusedxml import ElementTree as ET  # type: ignore
except ImportError:  # pragma: no cover — fallback if defusedxml not installed
    import xml.etree.ElementTree as ET  # nosec B405 - defusedxml preferred

from core.database import get_db
from core.event_bus import bus

logger = logging.getLogger(__name__)


def _safe_float(val, default: float = 0.0) -> float:
    try:
        return float(val)
    except (TypeError, ValueError):
        return default


class AnomalyDetector:
    """Detect market anomalies for a list of tickers.

    Parameters
    ----------
    watchlist : list[str]
        Ticker symbols to monitor (case-insensitive).
    policies : dict
        Policy thresholds (loaded from config); used by triage overrides.
    """

    def __init__(self, watchlist: list[str], policies: dict) -> None:
        self.watchlist = [t.upper() for t in watchlist]
        self.policies = policies
        logger.info("AnomalyDetector initialised  tickers=%d", len(self.watchlist))

    # ── public API ────────────────────────────────────────────────────────────

    def run_detection_cycle(self, session_id: str) -> list[dict]:
        """Run all 7 checks for every ticker in the watchlist.

        Returns a list of anomaly dicts (one per ticker that fired ≥ 1 signal).
        Trace events are written to the DB after the anomaly row exists so the
        NOT NULL FK constraint on trace_events.anomaly_id is satisfied.
        """
        logger.info("Detection cycle started  session=%s", session_id)
        anomalies: list[dict] = []

        for ticker in self.watchlist:
            try:
                signals = self._run_signals(ticker)
            except Exception as exc:
                logger.error("Signal sweep error  ticker=%s  err=%s", ticker, exc)
                continue

            if not signals:
                logger.debug("No signals for %s", ticker)
                continue

            if self.is_duplicate(ticker, session_id):
                logger.info("Duplicate suppressed  ticker=%s  session=%s",
                            ticker, session_id)
                continue

            severity = self.triage({"ticker": ticker, "signals": signals})
            anomaly = self._save_anomaly(ticker, session_id, signals, severity)
            anomaly_id: int = anomaly["id"]

            # Trace now that anomaly row exists
            self._trace(anomaly_id, "decision", ticker,
                        f"Cycle complete: {len(signals)} signals fired, "
                        f"severity={severity}, types="
                        f"{[s['signal_type'] for s in signals]}")

            anomalies.append(anomaly)
            bus.publish("anomaly_raised", {
                "ticker": ticker, "severity": severity,
                "anomaly_id": anomaly_id, "session_id": session_id,
            })

        bus.publish("cycle_complete", {
            "session_id": session_id, "anomaly_count": len(anomalies),
        })
        logger.info("Detection cycle done  session=%s  anomalies=%d",
                    session_id, len(anomalies))
        return anomalies

    def is_duplicate(self, ticker: str, session_id: str) -> bool:
        """True if there is already an *open* anomaly for *ticker* in *session_id*."""
        conn = get_db()
        row = conn.execute(
            """
            SELECT id FROM anomalies
            WHERE ticker = ? AND session_id = ? AND status = 'open'
            LIMIT 1
            """,
            (ticker, session_id),
        ).fetchone()
        return row is not None

    def triage(self, anomaly_dict: dict) -> str:
        """Return 'info', 'watch', or 'act'.

        act   : 3+ signals OR any single signal with magnitude >= 3.0 (extreme)
        watch : 2+ signals OR any single signal with magnitude >= 1.5 (high)
        info  : everything else (single, low-magnitude signal)
        """
        signals = anomaly_dict.get("signals", [])
        n = len(signals)
        max_mag = max((_safe_float(s.get("magnitude")) for s in signals), default=0.0)

        if n >= 3 or max_mag >= 3.0:
            return "act"
        if n >= 2 or max_mag >= 1.5:
            return "watch"
        return "info"

    # ── signal sweep ──────────────────────────────────────────────────────────

    def _run_signals(self, ticker: str) -> list[dict]:
        """Run all 7 detectors against *ticker*; return fired signal dicts."""
        stock = yf.Ticker(ticker)
        info: dict = {}
        try:
            info = stock.info or {}
        except Exception:
            logger.warning("yf.info unavailable for %s", ticker)

        try:
            hist_20 = stock.history(period="20d", interval="1d")
        except Exception:
            hist_20 = None

        ctx = {"stock": stock, "info": info, "hist_20": hist_20}

        detectors = [
            self._check_price_spike,
            self._check_volume_surge,
            self._check_premarkt_gap,
            self._check_news_shock,
            self._check_sec_filing,
            self._check_macro_shock,
            self._check_fundamental_drift,
        ]

        fired: list[dict] = []
        for det in detectors:
            try:
                sig = det(ticker, ctx)
                if sig:
                    sig["ticker"] = ticker
                    self._save_signal(ticker, sig)
                    fired.append(sig)
                    bus.publish("signal_detected", {
                        "ticker": ticker,
                        "signal_type": sig["signal_type"],
                        "magnitude": sig.get("magnitude"),
                    })
            except Exception as exc:
                logger.warning("Detector %s failed  ticker=%s  err=%s",
                               det.__name__, ticker, exc)
        return fired

    # ── individual detectors ──────────────────────────────────────────────────

    def _check_price_spike(self, ticker: str, ctx: dict) -> Optional[dict]:
        """Return fired signal if latest return > 3× 20-day volatility."""
        hist = ctx.get("hist_20")
        if hist is None or len(hist) < 5:
            return None
        returns = hist["Close"].pct_change().dropna()
        if len(returns) < 2:
            return None
        volatility = float(returns.std())
        if volatility == 0:
            return None
        latest_return = float(returns.iloc[-1])
        threshold = 3.0 * volatility
        magnitude = abs(latest_return) / volatility
        if abs(latest_return) > threshold:
            return self._make_sig("price_spike", latest_return, threshold, magnitude,
                                  {"volatility": volatility})
        return None

    def _check_volume_surge(self, ticker: str, ctx: dict) -> Optional[dict]:
        """Volume > 3× 20-day average."""
        hist = ctx.get("hist_20")
        if hist is None or len(hist) < 5:
            return None
        avg_vol = float(hist["Volume"].mean())
        curr_vol = float(hist["Volume"].iloc[-1])
        if avg_vol == 0:
            return None
        threshold = 3.0 * avg_vol
        magnitude = curr_vol / avg_vol
        if curr_vol > threshold:
            return self._make_sig("volume_surge", curr_vol, threshold, magnitude,
                                  {"avg_volume": avg_vol})
        return None

    def _check_premarkt_gap(self, ticker: str, ctx: dict) -> Optional[dict]:
        """Open > 2% from prior close."""
        hist = ctx.get("hist_20")
        if hist is None or len(hist) < 2:
            return None
        prev_close = float(hist["Close"].iloc[-2])
        today_open = float(hist["Open"].iloc[-1])
        if prev_close == 0:
            return None
        gap_pct = (today_open - prev_close) / prev_close
        threshold = 0.02
        magnitude = abs(gap_pct) / threshold
        if abs(gap_pct) > threshold:
            return self._make_sig("premarkt_gap", gap_pct, threshold, magnitude,
                                  {"prev_close": prev_close, "open": today_open})
        return None

    def _check_news_shock(self, ticker: str, ctx: dict) -> Optional[dict]:
        """Sentiment shifted > 0.3 from 24-h baseline stored in memory."""
        from core.memory import get_baseline

        stock = ctx["stock"]
        try:
            news = stock.news or []
        except Exception:
            return None
        if not news:
            return None

        _pos = {"beat", "surge", "record", "growth", "profit", "strong",
                "positive", "upgrade", "buy", "bullish"}
        _neg = {"miss", "drop", "loss", "cut", "downgrade", "lawsuit",
                "recall", "decline", "bearish", "sell"}

        def _score(text: str) -> float:
            words = set(text.lower().split())
            p = len(words & _pos)
            n = len(words & _neg)
            total = p + n
            return (p - n) / total if total > 0 else 0.0

        scores = [_score(item.get("title", "")) for item in news[:10]]
        avg_sentiment = sum(scores) / len(scores) if scores else 0.0

        baseline = get_baseline(ticker)
        baseline_sentiment = _safe_float(baseline.get("sentiment_24h_avg"), 0.0)
        delta = abs(avg_sentiment - baseline_sentiment)
        threshold = 0.3
        if delta > threshold:
            return self._make_sig("news_shock", avg_sentiment, threshold,
                                  delta / threshold,
                                  {"delta": delta, "baseline": baseline_sentiment,
                                   "headline_count": len(news)})
        return None

    def _check_sec_filing(self, ticker: str, ctx: dict) -> Optional[dict]:
        """New 8-K filed in last 24 hours via EDGAR ATOM feed."""
        search_url = (
            "https://www.sec.gov/cgi-bin/browse-edgar"
            f"?action=getcompany&company={urllib.parse.quote(ticker)}"
            "&type=8-K&dateb=&owner=include&count=5&search_text=&output=atom"
        )
        try:
            req = urllib.request.Request(
                search_url,
                headers={"User-Agent": "PortfolioGuardian research@example.com"},
            )
            with urllib.request.urlopen(req, timeout=6) as resp:
                xml_data = resp.read().decode("utf-8", errors="replace")

            root = ET.fromstring(xml_data)
            ns = {"atom": "http://www.w3.org/2005/Atom"}
            cutoff = datetime.datetime.utcnow() - datetime.timedelta(hours=24)

            for entry in root.findall("atom:entry", ns)[:5]:
                upd_el = entry.find("atom:updated", ns)
                if upd_el is None:
                    continue
                upd_str = upd_el.text or ""
                try:
                    upd_dt = datetime.datetime.fromisoformat(
                        upd_str.replace("Z", "+00:00")
                    ).replace(tzinfo=None)
                except ValueError:
                    continue
                if upd_dt >= cutoff:
                    return self._make_sig("sec_filing", 1.0, 1.0, 2.0,
                                         {"filing_date": upd_str, "type": "8-K"})
        except Exception as exc:
            logger.debug("SEC EDGAR check failed  ticker=%s  err=%s", ticker, exc)
        return None

    def _check_macro_shock(self, ticker: str, ctx: dict) -> Optional[dict]:
        """VIX > 25 OR VIX up 20%+ in 1 day."""
        try:
            vix_hist = yf.Ticker("^VIX").history(period="2d", interval="1d")
            if vix_hist is None or len(vix_hist) < 1:
                return None
            vix_now = float(vix_hist["Close"].iloc[-1])
            if vix_now > 25.0:
                return self._make_sig("macro_shock", vix_now, 25.0, vix_now / 25.0,
                                     {"vix": vix_now, "reason": "VIX > 25"})
            if len(vix_hist) >= 2:
                vix_prev = float(vix_hist["Close"].iloc[-2])
                if vix_prev > 0:
                    pct = (vix_now - vix_prev) / vix_prev
                    if pct >= 0.20:
                        return self._make_sig("macro_shock", pct, 0.20, pct / 0.20,
                                             {"vix": vix_now, "vix_prev": vix_prev,
                                              "reason": "VIX +20% in 1 day"})
        except Exception as exc:
            logger.debug("VIX fetch failed: %s", exc)
        return None

    def _check_fundamental_drift(self, ticker: str, ctx: dict) -> Optional[dict]:
        """P/E ratio 10%+ from stored baseline."""
        from core.memory import get_baseline

        info = ctx.get("info", {})
        pe = _safe_float(info.get("trailingPE") or info.get("forwardPE"), 0.0)
        if pe == 0.0:
            return None
        baseline = get_baseline(ticker)
        baseline_pe = _safe_float(baseline.get("pe_ratio"), 0.0)
        if baseline_pe == 0.0:
            return None
        drift = abs(pe - baseline_pe) / baseline_pe
        if drift >= 0.10:
            return self._make_sig("fundamental_drift", pe, baseline_pe, drift / 0.10,
                                  {"pe_current": pe, "pe_baseline": baseline_pe,
                                   "drift_pct": round(drift, 4)})
        return None

    # ── persistence helpers ───────────────────────────────────────────────────

    @staticmethod
    def _make_sig(
        signal_type: str,
        value: float,
        threshold: float,
        magnitude: float,
        extra: Optional[dict] = None,
    ) -> dict:
        raw: dict = {"threshold": threshold, "magnitude": magnitude}
        if extra:
            raw.update(extra)
        return {
            "signal_type": signal_type,
            "value": value,
            "threshold": threshold,
            "magnitude": magnitude,
            "raw_data": json.dumps(raw),
        }

    @staticmethod
    def _save_signal(ticker: str, sig: dict) -> int:
        conn = get_db()
        cur = conn.execute(
            "INSERT INTO signals (ticker, signal_type, value, raw_data) VALUES (?, ?, ?, ?)",
            (ticker, sig["signal_type"], sig["value"], sig.get("raw_data")),
        )
        conn.commit()
        return cur.lastrowid

    @staticmethod
    def _save_anomaly(
        ticker: str,
        session_id: str,
        signals: list[dict],
        severity: str,
    ) -> dict:
        signal_types_json = json.dumps([s["signal_type"] for s in signals])
        conn = get_db()
        cur = conn.execute(
            """
            INSERT INTO anomalies (ticker, severity, signal_types, session_id, status)
            VALUES (?, ?, ?, ?, 'open')
            """,
            (ticker, severity, signal_types_json, session_id),
        )
        conn.commit()
        anomaly_id = cur.lastrowid
        return {
            "id": anomaly_id,
            "session_id": session_id,
            "ticker": ticker,
            "severity": severity,
            "signal_types": signal_types_json,
            "signals": signals,
            "status": "open",
        }

    @staticmethod
    def _trace(anomaly_id: int, event_type: str, ticker: str, content: str) -> None:
        """Write a trace event; maps free-form types to the DB CHECK constraint values."""
        _map = {
            "thought": "thought", "tool_call": "tool_call",
            "observation": "observation", "decision": "decision",
        }
        db_et = _map.get(event_type, "thought")
        try:
            conn = get_db()
            conn.execute(
                """
                INSERT INTO trace_events (anomaly_id, agent_name, event_type, content)
                VALUES (?, 'AnomalyDetector', ?, ?)
                """,
                (anomaly_id, db_et, f"[{ticker}] {content}"),
            )
            conn.commit()
        except Exception as exc:
            logger.debug("Trace write failed: %s", exc)
        bus.publish("agent_thought", {
            "agent": "AnomalyDetector", "ticker": ticker,
            "event_type": event_type, "detail": content,
        })
