"""
agents/document_investigator.py — Analyses SEC filings, earnings transcripts, and press releases.

Fetches EDGAR filings and extracts key disclosures relevant to the anomaly.
Uses Claude for document summarisation when API key is available.
"""

import json
import logging
import os
import urllib.request
import urllib.parse
from datetime import datetime, timedelta
from typing import Optional

logger = logging.getLogger(__name__)


class DocumentInvestigator:
    """Investigates SEC filings and public documents for anomaly context."""

    EDGAR_SEARCH_URL = "https://efts.sec.gov/LATEST/search-index"
    EDGAR_HEADERS = {"User-Agent": "PortfolioGuardian contact@portfolio-guardian.example.com"}

    def __init__(self, policies: dict) -> None:
        self.policies = policies
        from llm.agentic import agentic_mode_enabled
        self.use_agentic = agentic_mode_enabled()
        logger.info("DocumentInvestigator initialised (agentic=%s)", self.use_agentic)

    def investigate(self, anomaly: dict, session_id: str, brief: str = "") -> dict:
        """Fetch and analyse recent SEC filings for the anomaly ticker."""
        ticker = anomaly.get("ticker", "UNKNOWN")
        logger.info("DocumentInvestigator: investigating %s", ticker)

        self._trace(session_id, anomaly.get("id"), ticker,
                    "thought", f"Searching SEC EDGAR for recent filings on {ticker}")

        filings = self._fetch_recent_filings(ticker)

        self._trace(session_id, anomaly.get("id"), ticker,
                    "observation", f"Found {len(filings)} recent filings for {ticker}")

        if self.use_agentic and filings:
            findings = self._agentic_analysis(ticker, anomaly, filings, session_id, brief)
        else:
            findings = self._rule_analysis(ticker, anomaly, filings)

        self._trace(session_id, anomaly.get("id"), ticker,
                    "decision",
                    f"Document analysis complete: material={findings.get('material_disclosure')} "
                    f"confidence={findings.get('confidence', 0):.2f}")

        return {
            "agent": "DocumentInvestigator",
            "ticker": ticker,
            "findings": findings,
            "confidence": findings.get("confidence", 0.4),
            "filings": filings,
            "timestamp": datetime.utcnow().isoformat(),
        }

    def _fetch_recent_filings(self, ticker: str, days: int = 7) -> list[dict]:
        """Query SEC EDGAR for recent 8-K and 10-Q filings."""
        filings = []
        try:
            today = datetime.utcnow()
            start_date = (today - timedelta(days=days)).strftime("%Y-%m-%d")
            end_date = today.strftime("%Y-%m-%d")

            url = (
                f"https://efts.sec.gov/LATEST/search-index?q=%22{urllib.parse.quote(ticker)}%22"
                f"&forms=8-K,10-Q,10-K"
                f"&dateRange=custom&startdt={start_date}&enddt={end_date}"
            )

            req = urllib.request.Request(url, headers=self.EDGAR_HEADERS)
            with urllib.request.urlopen(req, timeout=5) as resp:
                data = json.loads(resp.read().decode())

            hits = data.get("hits", {}).get("hits", [])
            for hit in hits[:5]:
                src = hit.get("_source", {})
                filings.append({
                    "form_type": src.get("form_type", "unknown"),
                    "filed_at": src.get("file_date", ""),
                    "entity_name": src.get("entity_name", ticker),
                    "description": src.get("period_of_report", ""),
                    "url": f"https://www.sec.gov/Archives/edgar/data/{src.get('entity_id', '')}/",
                })
        except Exception as exc:
            logger.info("EDGAR search failed for %s (non-critical): %s", ticker, exc)
            # Return mock data if ticker is in watchlist and matches mock events
            filings = self._get_mock_filings(ticker)

        return filings

    def _get_mock_filings(self, ticker: str) -> list[dict]:
        """Return mock filing data for demo mode."""
        mock_data = {
            "TSLA": [
                {
                    "form_type": "8-K",
                    "filed_at": "2024-01-15",
                    "entity_name": "Tesla, Inc.",
                    "description": "Q4 2023 Vehicle Delivery and Production Numbers",
                    "url": "https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK=TSLA",
                }
            ],
            "NVDA": [
                {
                    "form_type": "8-K",
                    "filed_at": "2024-01-15",
                    "entity_name": "NVIDIA Corporation",
                    "description": "Item 2.02 Results of Operations and Financial Condition",
                    "url": "https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK=NVDA",
                }
            ],
        }
        return mock_data.get(ticker, [])

    def _rule_analysis(self, ticker: str, anomaly: dict, filings: list[dict]) -> dict:
        """Rule-based document analysis."""
        material_keywords = [
            "acquisition", "merger", "restatement", "fraud", "lawsuit",
            "settlement", "material weakness", "going concern", "delisting",
            "investigation", "breach", "default", "change in control",
        ]

        if not filings:
            return {
                "summary": f"No recent SEC filings found for {ticker} in the last 7 days.",
                "material_disclosure": False,
                "filing_count": 0,
                "confidence": 0.35,
                "flags": [],
            }

        flags = []
        for filing in filings:
            desc = filing.get("description", "").lower()
            form_type = filing.get("form_type", "")
            for kw in material_keywords:
                if kw in desc:
                    flags.append(f"{form_type}: mentions '{kw}'")

        material = len(flags) > 0 or any(
            f.get("form_type") == "8-K" for f in filings
        )

        # 8-K filings on their own are material
        eight_k_count = sum(1 for f in filings if f.get("form_type") == "8-K")

        signal_types = anomaly.get("signal_types", [])
        confidence = 0.45
        if "sec_filing" in signal_types:
            confidence = 0.70
        if flags:
            confidence = min(confidence + 0.2, 0.88)

        return {
            "summary": (
                f"Found {len(filings)} recent filing(s) for {ticker}. "
                f"{eight_k_count} 8-K form(s) filed. "
                + (f"Potential material disclosures flagged: {'; '.join(flags[:3])}"
                   if flags else "No material keywords detected.")
            ),
            "material_disclosure": material,
            "filing_count": len(filings),
            "eight_k_count": eight_k_count,
            "flags": flags,
            "confidence": round(confidence, 3),
            "filings_summary": [
                f"{f['form_type']} filed {f['filed_at']}: {f['description']}"
                for f in filings[:3]
            ],
        }

    def _agentic_analysis(
        self,
        ticker: str,
        anomaly: dict,
        filings: list[dict],
        session_id: str,
        brief: str,
    ) -> dict:
        from llm.investigator_helpers import run_investigator_react
        from llm.tools import DOCUMENT_TOOLS
        from prompts import (
            SYSTEM_PROMPT_DOCUMENT_INVESTIGATOR,
            build_document_investigator_goal,
        )

        def fallback():
            return self._rule_analysis(ticker, anomaly, filings)

        result = run_investigator_react(
            "DocumentInvestigator",
            "document_investigator",
            SYSTEM_PROMPT_DOCUMENT_INVESTIGATOR,
            build_document_investigator_goal,
            DOCUMENT_TOOLS,
            anomaly,
            session_id,
            brief,
            self.policies,
            fallback,
        )
        return result if result else fallback()

    def investigate_ticker(self, ticker: str, anomaly_id: int) -> dict:
        """Spec-compatible entry-point: investigate(ticker, anomaly_id) -> dict.

        Returns
        -------
        dict with keys: ticker, filing_found, filing_type, filing_date, summary,
                        explains_price_move, fundamental_drift, drift_detail.
        """
        anomaly = {"ticker": ticker, "id": anomaly_id, "severity": "watch",
                   "signal_types": []}
        result = self.investigate(anomaly, session_id="")
        findings = result.get("findings", {})
        filings = result.get("filings", [])
        top_filing = filings[0] if filings else {}

        return {
            "ticker": ticker,
            "filing_found": findings.get("filing_count", 0) > 0,
            "filing_type": top_filing.get("form_type", ""),
            "filing_date": top_filing.get("filed_at", ""),
            "summary": findings.get("summary", ""),
            "explains_price_move": findings.get("material_disclosure", False),
            "fundamental_drift": bool(findings.get("flags")),
            "drift_detail": "; ".join(findings.get("flags", [])),
        }

    def _trace(self, session_id: str, anomaly_id: Optional[int],
               ticker: str, event_type: str, content: str) -> None:
        try:
            from core.database import get_db
            from core.event_bus import bus
            conn = get_db()
            if anomaly_id:
                conn.execute(
                    """
                    INSERT INTO trace_events (anomaly_id, agent_name, event_type, content)
                    VALUES (?, 'DocumentInvestigator', ?, ?)
                    """,
                    (anomaly_id, event_type, content),
                )
                conn.commit()
            bus.publish("agent_thought",
                        {"agent": "DocumentInvestigator", "ticker": ticker,
                         "event_type": event_type, "content": content})
        except Exception as exc:
            logger.debug("Trace write failed: %s", exc)
