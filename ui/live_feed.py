"""
ui/live_feed.py — Live signal feed and anomaly chart panel.

render_live_feed(db_conn):
  • Shows the last 50 signals from the DB, colour-coded by type.
  • Renders a Plotly candlestick/OHLCV chart for NVDA (5-day 1h bars)
    with scatter markers wherever anomalies were detected.
"""

import json
import logging
from datetime import datetime

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

logger = logging.getLogger(__name__)

# Severity colour mapping (Streamlit metric / dataframe styling)
_TYPE_COLOURS = {
    "price_spike": "#ff4b4b",    # red
    "macro_shock": "#ff4b4b",    # red
    "news_shock": "#ffa726",     # orange
    "volume_surge": "#ffa726",   # orange
    "sec_filing": "#ffa726",     # orange
    "fundamental_drift": "#42a5f5",  # blue
    "premarkt_gap": "#ab47bc",   # purple
    "sentiment": "#26a69a",      # teal
    "macro": "#ff4b4b",
    "price": "#ff4b4b",
    "volume": "#ffa726",
    "info": "#66bb6a",           # green
}

_SEVERITY_BADGE = {
    "act": "🔴",
    "watch": "🟡",
    "info": "🟢",
}


def render_live_feed(db_conn) -> None:
    """Render the live signal feed and NVDA price chart."""
    st.subheader("📡 Live Signal Feed")

    col1, col2, col3, col4 = st.columns(4)
    _render_signal_metrics(db_conn, col1, col2, col3, col4)

    st.markdown("---")

    # Two-column layout: signals table + anomaly list
    feed_col, anomaly_col = st.columns([3, 2])

    with feed_col:
        _render_signals_table(db_conn)

    with anomaly_col:
        _render_anomaly_list(db_conn)

    st.markdown("---")
    _render_nvda_chart(db_conn)


def _render_signal_metrics(db_conn, col1, col2, col3, col4) -> None:
    """Show summary metric cards for the last hour of signals."""
    try:
        row = db_conn.execute(
            """
            SELECT
                COUNT(*) AS total,
                SUM(CASE WHEN signal_type IN ('price_spike','price','macro','macro_shock') THEN 1 ELSE 0 END) AS critical,
                SUM(CASE WHEN signal_type IN ('volume_surge','volume','news_shock','sec_filing','sentiment') THEN 1 ELSE 0 END) AS warnings,
                COUNT(DISTINCT ticker) AS tickers
            FROM signals
            WHERE timestamp >= datetime('now', '-1 hour')
            """
        ).fetchone()

        total = row["total"] if row else 0
        critical = row["critical"] if row else 0
        warnings = row["warnings"] if row else 0
        tickers = row["tickers"] if row else 0

        with col1:
            st.metric("Signals (1h)", total)
        with col2:
            st.metric("🔴 Critical", critical)
        with col3:
            st.metric("🟡 Warnings", warnings)
        with col4:
            st.metric("Tickers Active", tickers)
    except Exception as exc:
        logger.warning("Signal metrics failed: %s", exc)
        with col1:
            st.metric("Signals", "—")


def _render_signals_table(db_conn) -> None:
    """Show last 50 signals as a styled dataframe."""
    st.markdown("**Recent Signals**")
    try:
        rows = db_conn.execute(
            """
            SELECT ticker, signal_type, value, timestamp, raw_data
            FROM signals
            ORDER BY id DESC
            LIMIT 50
            """
        ).fetchall()

        if not rows:
            st.info("No signals yet. Start a cycle or enable Mock Mode to inject demo data.")
            return

        records = []
        for row in rows:
            raw = {}
            if row["raw_data"]:
                try:
                    raw = json.loads(row["raw_data"])
                except json.JSONDecodeError:
                    pass

            sig_type = row["signal_type"] or "unknown"
            colour = _TYPE_COLOURS.get(sig_type, "#90a4ae")

            # Format timestamp to HH:MM:SS
            ts_str = row["timestamp"] or ""
            try:
                ts_dt = datetime.fromisoformat(ts_str.replace("Z", "+00:00").replace("+00:00", ""))
                ts_display = ts_dt.strftime("%H:%M:%S")
            except Exception:
                ts_display = ts_str[-8:] if len(ts_str) >= 8 else ts_str

            extra_info = ""
            if sig_type in ("news_shock", "sentiment") and raw.get("headline"):
                extra_info = raw["headline"][:60] + "…"
            elif sig_type == "sec_filing":
                extra_info = raw.get("filing_type", "") + ": " + raw.get("summary", "")[:50]

            records.append({
                "Time": ts_display,
                "Ticker": row["ticker"],
                "Type": sig_type.replace("_", " ").title(),
                "Value": f"{float(row['value'] or 0):.3f}" if row["value"] is not None else "—",
                "Detail": extra_info or "—",
                "_colour": colour,
            })

        df = pd.DataFrame(records)
        display_df = df.drop(columns=["_colour"])

        # Colour rows by type
        def colour_row(row_data):
            sig = row_data["Type"].lower().replace(" ", "_")
            col = _TYPE_COLOURS.get(sig, "#1e1e2e")
            return [f"background-color: {col}22" for _ in row_data]

        styled = display_df.style.apply(colour_row, axis=1)
        st.dataframe(styled, use_container_width=True, height=400)

    except Exception as exc:
        st.error(f"Signal feed error: {exc}")
        logger.error("Signal feed render failed: %s", exc)


def _render_anomaly_list(db_conn) -> None:
    """Show recent anomalies with severity badges."""
    st.markdown("**Recent Anomalies**")
    try:
        rows = db_conn.execute(
            """
            SELECT ticker, severity, signal_types, status, detected_at
            FROM anomalies
            ORDER BY id DESC
            LIMIT 20
            """
        ).fetchall()

        if not rows:
            st.info("No anomalies detected yet.")
            return

        for row in rows:
            severity = row["severity"] or "info"
            badge = _SEVERITY_BADGE.get(severity, "⚪")
            ticker = row["ticker"]
            try:
                sig_types = json.loads(row["signal_types"] or "[]")
                sig_display = ", ".join(str(s) for s in sig_types[:3])
            except Exception:
                sig_display = row["signal_types"] or "—"

            ts_str = row["detected_at"] or ""
            try:
                ts_dt = datetime.fromisoformat(ts_str.replace("Z", ""))
                ts_display = ts_dt.strftime("%H:%M:%S")
            except Exception:
                ts_display = ts_str[-8:] if len(ts_str) >= 8 else ts_str

            status_icon = "✅" if row["status"] == "closed" else "🔄"
            st.markdown(
                f"{badge} **{ticker}** `{severity.upper()}` {status_icon} "
                f"<small>{ts_display} — {sig_display}</small>",
                unsafe_allow_html=True,
            )

    except Exception as exc:
        st.error(f"Anomaly list error: {exc}")
        logger.error("Anomaly list render failed: %s", exc)


def _render_nvda_chart(db_conn) -> None:
    """Render a Plotly OHLCV chart for NVDA (5-day 1h) with anomaly markers."""
    st.markdown("**NVDA — 5-Day Price Chart (1h bars)**")

    # Fetch NVDA anomaly timestamps from DB
    anomaly_times: list[str] = []
    try:
        rows = db_conn.execute(
            """
            SELECT detected_at FROM anomalies
            WHERE ticker = 'NVDA'
            ORDER BY detected_at DESC
            LIMIT 20
            """
        ).fetchall()
        anomaly_times = [r["detected_at"] for r in rows if r["detected_at"]]
    except Exception as exc:
        logger.debug("Anomaly time fetch failed: %s", exc)

    # Try to fetch live data; fall back to synthetic demo data
    df = _fetch_nvda_ohlcv()

    if df is None or df.empty:
        st.info("NVDA price data unavailable — connect to internet or check yfinance.")
        return

    fig = go.Figure()

    # Candlestick trace
    fig.add_trace(
        go.Candlestick(
            x=df.index,
            open=df["Open"],
            high=df["High"],
            low=df["Low"],
            close=df["Close"],
            name="NVDA",
            increasing_line_color="#26a69a",
            decreasing_line_color="#ef5350",
        )
    )

    # Volume bars (secondary y-axis)
    if "Volume" in df.columns:
        fig.add_trace(
            go.Bar(
                x=df.index,
                y=df["Volume"],
                name="Volume",
                marker_color="rgba(100, 181, 246, 0.3)",
                yaxis="y2",
            )
        )

    # Anomaly markers
    for ts_str in anomaly_times:
        try:
            ts_dt = datetime.fromisoformat(ts_str.replace("Z", ""))
            # Find nearest bar price
            nearest_idx = df.index.get_indexer([ts_dt], method="nearest")
            if len(nearest_idx) > 0 and nearest_idx[0] >= 0:
                close_price = float(df["Close"].iloc[nearest_idx[0]])
                fig.add_trace(
                    go.Scatter(
                        x=[ts_dt],
                        y=[close_price * 1.005],
                        mode="markers",
                        marker=dict(symbol="triangle-down", size=14, color="#ff4b4b"),
                        name="Anomaly",
                        showlegend=False,
                        hovertext=f"Anomaly at {ts_str}",
                    )
                )
        except Exception:
            pass

    fig.update_layout(
        height=400,
        template="plotly_dark",
        xaxis_rangeslider_visible=False,
        showlegend=True,
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
        yaxis=dict(title="Price (USD)", side="left"),
        yaxis2=dict(
            title="Volume",
            overlaying="y",
            side="right",
            showgrid=False,
        ),
        margin=dict(l=20, r=20, t=10, b=20),
    )

    st.plotly_chart(fig, use_container_width=True)


@st.cache_data(ttl=300)
def _fetch_nvda_ohlcv() -> "pd.DataFrame | None":
    """Fetch NVDA 5-day 1h OHLCV bars, cached for 5 minutes."""
    try:
        import yfinance as yf
        df = yf.Ticker("NVDA").history(period="5d", interval="1h")
        return df if not df.empty else None
    except Exception as exc:
        logger.warning("NVDA OHLCV fetch failed: %s", exc)
        return None
