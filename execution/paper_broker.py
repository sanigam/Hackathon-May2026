"""
execution/paper_broker.py — Paper trading broker backed by SQLite.

Maintains a simulated portfolio with real-time price updates via yfinance.
All trades are recorded immutably in paper_trades.
"""

import logging
import json
from datetime import datetime, timezone
from typing import Optional

import yfinance as yf

from core.database import get_db

logger = logging.getLogger(__name__)

# Default seed portfolio: {ticker: (shares, cost_basis_per_share)}
_DEFAULT_PORTFOLIO = {
    "NVDA": (100, 450.0),
    "AAPL": (50, 180.0),
    "MSFT": (30, 380.0),
    "TSLA": (20, 200.0),
    "AMD":  (80, 150.0),
}


class PaperBroker:
    """Simulated broker that stores positions and trades in SQLite."""

    def __init__(self) -> None:
        self._init_tables()
        self._seed_if_empty()
        logger.info("PaperBroker initialised")

    # ------------------------------------------------------------------
    # Schema setup
    # ------------------------------------------------------------------

    def _init_tables(self) -> None:
        conn = get_db()
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS paper_portfolio (
                id            INTEGER PRIMARY KEY AUTOINCREMENT,
                ticker        TEXT NOT NULL UNIQUE,
                shares        REAL NOT NULL,
                cost_basis    REAL NOT NULL,
                current_price REAL NOT NULL DEFAULT 0.0,
                last_updated  TEXT NOT NULL DEFAULT (datetime('now'))
            );
            CREATE INDEX IF NOT EXISTS idx_pp_ticker ON paper_portfolio(ticker);

            CREATE TABLE IF NOT EXISTS paper_trades (
                id        INTEGER PRIMARY KEY AUTOINCREMENT,
                ticker    TEXT NOT NULL,
                action    TEXT NOT NULL CHECK(action IN ('buy','sell')),
                shares    REAL NOT NULL,
                price     REAL NOT NULL,
                timestamp TEXT NOT NULL DEFAULT (datetime('now')),
                reason    TEXT
            );
            CREATE INDEX IF NOT EXISTS idx_pt_ticker ON paper_trades(ticker);
            """
        )
        conn.commit()
        logger.debug("paper_portfolio and paper_trades tables ready")

    def _seed_if_empty(self) -> None:
        conn = get_db()
        count = conn.execute(
            "SELECT COUNT(*) AS n FROM paper_portfolio"
        ).fetchone()["n"]
        if count == 0:
            logger.info("Seeding default portfolio")
            for ticker, (shares, cost_basis) in _DEFAULT_PORTFOLIO.items():
                conn.execute(
                    """
                    INSERT INTO paper_portfolio (ticker, shares, cost_basis, current_price)
                    VALUES (?, ?, ?, ?)
                    """,
                    (ticker, shares, cost_basis, cost_basis),
                )
            conn.commit()
            # Attempt a live price refresh; fall back to cost_basis silently
            try:
                self.update_prices()
            except Exception as exc:
                logger.warning("Initial price refresh failed: %s", exc)

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def get_portfolio(self) -> dict:
        """Return {ticker: {shares, cost_basis, current_price, market_value, pnl_pct}}."""
        conn = get_db()
        rows = conn.execute(
            "SELECT ticker, shares, cost_basis, current_price FROM paper_portfolio"
        ).fetchall()
        portfolio = {}
        for row in rows:
            shares = row["shares"]
            cost_basis = row["cost_basis"]
            current_price = row["current_price"]
            market_value = shares * current_price
            cost_total = shares * cost_basis
            pnl_pct = ((market_value - cost_total) / cost_total * 100) if cost_total else 0.0
            portfolio[row["ticker"]] = {
                "shares": shares,
                "cost_basis": cost_basis,
                "current_price": current_price,
                "market_value": round(market_value, 2),
                "pnl_pct": round(pnl_pct, 4),
            }
        return portfolio

    def get_total_value(self) -> float:
        """Sum of all position market values."""
        portfolio = self.get_portfolio()
        total = sum(pos["market_value"] for pos in portfolio.values())
        return round(total, 2)

    def get_position_pct(self, ticker: str) -> float:
        """Return ticker's market value as a percentage of total portfolio."""
        portfolio = self.get_portfolio()
        if ticker not in portfolio:
            return 0.0
        total = sum(pos["market_value"] for pos in portfolio.values())
        if total == 0:
            return 0.0
        pct = portfolio[ticker]["market_value"] / total * 100
        return round(pct, 4)

    def trim_position(self, ticker: str, pct: float, reason: str = "") -> dict:
        """Sell *pct* percent of shares held for *ticker*.

        Returns a receipt dict with details of the executed trade.
        """
        if not (0 < pct <= 100):
            raise ValueError(f"pct must be between 0 and 100, got {pct}")

        conn = get_db()
        row = conn.execute(
            "SELECT shares, cost_basis, current_price FROM paper_portfolio WHERE ticker = ?",
            (ticker,),
        ).fetchone()
        if row is None:
            raise KeyError(f"Ticker {ticker} not found in paper_portfolio")

        current_shares = row["shares"]
        price = row["current_price"]
        cost_basis = row["cost_basis"]

        shares_to_sell = round(current_shares * (pct / 100.0), 6)
        new_shares = round(current_shares - shares_to_sell, 6)
        proceeds = round(shares_to_sell * price, 2)
        timestamp = datetime.now(timezone.utc).isoformat()

        # Persist the trade
        cur = conn.execute(
            """
            INSERT INTO paper_trades (ticker, action, shares, price, timestamp, reason)
            VALUES (?, 'sell', ?, ?, ?, ?)
            """,
            (ticker, shares_to_sell, price, timestamp, reason),
        )
        trade_id = cur.lastrowid

        # Update position
        conn.execute(
            """
            UPDATE paper_portfolio
               SET shares = ?, last_updated = ?
             WHERE ticker = ?
            """,
            (new_shares, timestamp, ticker),
        )
        conn.commit()

        receipt = {
            "trade_id": trade_id,
            "ticker": ticker,
            "action": "sell",
            "shares_sold": shares_to_sell,
            "shares_remaining": new_shares,
            "price": price,
            "proceeds": proceeds,
            "cost_basis": cost_basis,
            "pnl": round(proceeds - shares_to_sell * cost_basis, 2),
            "reason": reason,
            "timestamp": timestamp,
        }
        logger.info(
            "TRADE | SELL %.4f %s @ $%.2f (%.1f%% trim) reason=%s",
            shares_to_sell, ticker, price, pct, reason,
        )
        return receipt

    def update_prices(self) -> None:
        """Refresh current_price for all tickers using yfinance fast_info."""
        conn = get_db()
        tickers = [
            row["ticker"]
            for row in conn.execute("SELECT ticker FROM paper_portfolio").fetchall()
        ]
        if not tickers:
            return

        logger.debug("Fetching live prices for: %s", tickers)
        now = datetime.now(timezone.utc).isoformat()
        for ticker in tickers:
            try:
                info = yf.Ticker(ticker).fast_info
                price = float(info.last_price)
                conn.execute(
                    "UPDATE paper_portfolio SET current_price = ?, last_updated = ? WHERE ticker = ?",
                    (price, now, ticker),
                )
                logger.debug("%s → $%.4f", ticker, price)
            except Exception as exc:
                logger.warning("Price fetch failed for %s: %s", ticker, exc)
        conn.commit()
        logger.info("Prices refreshed for %d tickers", len(tickers))
