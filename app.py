"""
app.py — Portfolio Guardian Streamlit entry point.

Starts the orchestrator in a background thread, renders the 4-tab UI,
and auto-refreshes every 2 seconds.
"""

import logging
import os
import sys
import threading
import time
from pathlib import Path

# ── Bootstrap: ensure project root is on the Python path ──────────────────────
_ROOT = Path(__file__).parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from dotenv import load_dotenv
load_dotenv(_ROOT / ".env", override=False)

import streamlit as st

# ── Page config MUST come before any other st calls ───────────────────────────
st.set_page_config(
    page_title="Portfolio Guardian",
    page_icon="🛡️",
    layout="wide",
    initial_sidebar_state="expanded",
)

import yaml

from core.database import get_db, init_db

# ── Logging setup ──────────────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s — %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger(__name__)


# ── Constants ──────────────────────────────────────────────────────────────────
TICK_SECONDS = int(os.environ.get("TICK_SECONDS", "60"))
POLICIES_PATH = _ROOT / "policies.yaml"


# ── Helper functions ──────────────────────────────────────────────────────────

def _load_policies() -> dict:
    """Load policies.yaml; return defaults if missing."""
    try:
        with open(POLICIES_PATH, "r") as f:
            return yaml.safe_load(f) or {}
    except FileNotFoundError:
        logger.warning("policies.yaml not found — using defaults")
        return {
            "watchlist": ["NVDA", "AAPL", "MSFT", "TSLA", "AMD"],
            "auto_execute_min_confidence": 0.85,
            "auto_execute_max_impact_usd": 250.0,
            "position_limit_pct": 10.0,
            "portfolio_var_limit_pct": 3.0,
        }


def _check_yfinance() -> bool:
    """Quick connectivity check: can we fetch AAPL last price?"""
    try:
        import yfinance as yf
        info = yf.Ticker("AAPL").fast_info
        _ = float(info.last_price)
        return True
    except Exception:
        return False


def _init_orchestrator(policies: dict, mock_mode: bool) -> "GuardianOrchestrator":
    """Create and start the orchestrator. Called in a background thread."""
    from core.orchestrator import GuardianOrchestrator
    init_db()
    orch = GuardianOrchestrator(policies=policies, mock_mode=mock_mode)

    def _baseline_thread():
        try:
            orch.initialize_baselines()
        except Exception as exc:
            logger.warning("Baseline init failed (non-fatal): %s", exc)

    t = threading.Thread(target=_baseline_thread, daemon=True, name="baseline-init")
    t.start()

    orch.start_background_loop(tick_seconds=TICK_SECONDS)
    return orch


def _get_circuit_breaker_states() -> dict[str, str]:
    """Return {name: state_string} for key providers."""
    names = ["yfinance", "stooq", "sec_edgar", "rss_provider"]
    states = {}
    try:
        from recovery.circuit_breaker import get_breaker
        for name in names:
            try:
                breaker = get_breaker(name)
                states[name] = getattr(breaker, "_state", "CLOSED").upper()
            except Exception:
                states[name] = "CLOSED"
    except ImportError:
        for name in names:
            states[name] = "CLOSED"
    return states


def _render_header(mock_mode: bool, yf_ok: bool) -> None:
    """Render the top-of-page status bar."""
    col1, col2, col3, col4, col5 = st.columns([3, 1, 1, 2, 2])

    with col1:
        st.title("🛡️ Portfolio Guardian")

    with col2:
        if mock_mode:
            st.markdown(
                "<span style='background:#ffa726; color:#000; padding:4px 8px; "
                "border-radius:4px; font-weight:bold;'>🎭 MOCK</span>",
                unsafe_allow_html=True,
            )
        else:
            st.markdown(
                "<span style='background:#66bb6a; color:#000; padding:4px 8px; "
                "border-radius:4px; font-weight:bold;'>🔴 LIVE</span>",
                unsafe_allow_html=True,
            )

    with col3:
        if yf_ok:
            st.markdown(
                "<span style='background:#26a69a22; color:#26a69a; padding:4px 8px; "
                "border-radius:4px;'>📡 yfinance ✓</span>",
                unsafe_allow_html=True,
            )
        else:
            st.markdown(
                "<span style='background:#ef535022; color:#ef5350; padding:4px 8px; "
                "border-radius:4px;'>📡 yfinance ✗</span>",
                unsafe_allow_html=True,
            )

    with col4:
        cb_states = _get_circuit_breaker_states()
        open_count = sum(1 for s in cb_states.values() if s == "OPEN")
        if open_count:
            st.markdown(
                f"<span style='color:#ef5350;'>⚡ {open_count} breaker(s) OPEN</span>",
                unsafe_allow_html=True,
            )
        else:
            st.markdown(
                "<span style='color:#66bb6a;'>✓ All breakers CLOSED</span>",
                unsafe_allow_html=True,
            )

    with col5:
        orch = st.session_state.get("orchestrator")
        if orch:
            last_tick = orch._last_cycle_ts or "—"
            cycle = orch._cycle_count
            st.caption(f"Cycle #{cycle} | Last tick: {last_tick}")


def _render_sidebar(policies: dict) -> dict:
    """Render settings sidebar and return updated settings dict."""
    st.sidebar.title("⚙️ Settings")

    # Mock mode toggle
    current_mock = st.session_state.get("mock_mode", False)
    mock_mode = st.sidebar.toggle(
        "Mock Mode",
        value=current_mock,
        help="Use pre-recorded demo events instead of live market data",
        key="mock_toggle",
    )

    if mock_mode != current_mock:
        st.session_state["mock_mode"] = mock_mode
        orch = st.session_state.get("orchestrator")
        if orch:
            orch.mock_mode = mock_mode
            if mock_mode:
                st.sidebar.success("Injecting mock NVDA spike...")
                threading.Thread(
                    target=orch.run_mock_cycle, daemon=True, name="mock-cycle"
                ).start()

    st.sidebar.markdown("---")

    # Watchlist
    st.sidebar.markdown("**Watchlist**")
    watchlist = policies.get("watchlist", [])
    st.sidebar.markdown(" ".join(f"`{t}`" for t in watchlist))

    st.sidebar.markdown("---")

    # Threshold sliders
    st.sidebar.markdown("**Detection Thresholds**")
    price_mult = st.sidebar.slider(
        "Price spike multiplier",
        min_value=1.0, max_value=5.0,
        value=float(policies.get("price_spike_multiplier", 3.0)),
        step=0.5,
        key="price_spike_mult",
    )
    volume_mult = st.sidebar.slider(
        "Volume surge multiplier",
        min_value=1.0, max_value=5.0,
        value=float(policies.get("volume_surge_multiplier", 3.0)),
        step=0.5,
        key="volume_surge_mult",
    )
    news_thresh = st.sidebar.slider(
        "News shock threshold",
        min_value=0.1, max_value=0.5,
        value=float(policies.get("news_shock_threshold", 0.3)),
        step=0.05,
        key="news_shock_thresh",
    )

    st.sidebar.markdown("---")
    st.sidebar.markdown("**Auto-Execute Policy**")

    auto_min_conf = st.sidebar.slider(
        "Min confidence for auto-execute",
        min_value=0.5, max_value=1.0,
        value=float(policies.get("auto_execute_min_confidence", 0.85)),
        step=0.05,
        key="auto_min_conf",
    )
    auto_max_impact = st.sidebar.number_input(
        "Max impact $ for auto-execute",
        min_value=0.0, max_value=10000.0,
        value=float(policies.get("auto_execute_max_impact_usd", 250.0)),
        step=50.0,
        key="auto_max_impact",
    )

    st.sidebar.markdown("---")

    # Force Tick button
    if st.sidebar.button("⚡ Force Tick", key="force_tick_btn"):
        orch = st.session_state.get("orchestrator")
        if orch:
            st.sidebar.info("Running cycle...")
            if mock_mode:
                threading.Thread(
                    target=orch.run_mock_cycle, daemon=True, name="force-mock"
                ).start()
            else:
                threading.Thread(
                    target=orch.run_cycle, daemon=True, name="force-cycle"
                ).start()
            st.sidebar.success("Cycle triggered!")
        else:
            st.sidebar.error("Orchestrator not running.")

    # Force Reflect button
    if st.sidebar.button("🧠 Force Reflect", key="sidebar_force_reflect"):
        try:
            from agents.reflection_agent import ReflectionAgent
            import uuid
            agent = ReflectionAgent()
            session_id = f"manual::{uuid.uuid4()}"
            result = agent.reflect_session(session_id)
            lessons = result.get("lessons", []) if isinstance(result, dict) else []
            st.sidebar.success(f"Reflect done: {len(lessons)} lesson(s)")
        except Exception as exc:
            st.sidebar.error(f"Reflect failed: {exc}")

    st.sidebar.markdown("---")
    st.sidebar.caption("⚠️ Not financial advice. Demo / educational use only.")

    return {
        **policies,
        "price_spike_multiplier": price_mult,
        "volume_surge_multiplier": volume_mult,
        "news_shock_threshold": news_thresh,
        "auto_execute_min_confidence": auto_min_conf,
        "auto_execute_max_impact_usd": auto_max_impact,
    }


# ── Main app ───────────────────────────────────────────────────────────────────

def main() -> None:
    """Main Streamlit application."""

    # ── Session state initialisation ─────────────────────────────────────────
    if "mock_mode" not in st.session_state:
        st.session_state["mock_mode"] = False

    if "refresh_count" not in st.session_state:
        st.session_state["refresh_count"] = 0

    if "yf_status" not in st.session_state:
        # Run connectivity check once at startup
        st.session_state["yf_status"] = _check_yfinance()

    if "policies" not in st.session_state:
        st.session_state["policies"] = _load_policies()

    # ── API key warning ────────────────────────────────────────────────────────
    from llm.agentic import agentic_mode_enabled

    if not agentic_mode_enabled():
        st.warning(
            "⚠️ **GEMINI_API_KEY required** for AI agents. Running rule-based fallbacks only. "
            "Set `GEMINI_API_KEY` in `.env` to enable ReAct + tools "
            f"(max {os.environ.get('MAX_REACT_STEPS', '8')} steps per agent).",
            icon="⚠️",
        )
    else:
        st.success(
            f"✅ **Agentic ReAct** (Gemini) — max {os.environ.get('MAX_REACT_STEPS', '8')} steps per agent",
            icon="🤖",
        )

    # ── Start orchestrator if not already running ──────────────────────────────
    if "orchestrator" not in st.session_state:
        with st.spinner("Initialising Portfolio Guardian..."):
            try:
                policies = st.session_state["policies"]
                mock_mode = st.session_state["mock_mode"]
                orch = _init_orchestrator(policies, mock_mode)
                st.session_state["orchestrator"] = orch
                logger.info("Orchestrator stored in session state")
            except Exception as exc:
                st.error(f"Failed to start orchestrator: {exc}")
                logger.exception("Orchestrator startup failed")
                st.stop()

    orchestrator = st.session_state["orchestrator"]
    policies = st.session_state["policies"]
    mock_mode = st.session_state["mock_mode"]
    yf_ok = st.session_state["yf_status"]

    # ── Sidebar ────────────────────────────────────────────────────────────────
    updated_policies = _render_sidebar(policies)
    if updated_policies != policies:
        st.session_state["policies"] = updated_policies

    # ── Header ─────────────────────────────────────────────────────────────────
    _render_header(mock_mode, yf_ok)

    # ── Get DB connection ──────────────────────────────────────────────────────
    try:
        db_conn = get_db()
    except Exception as exc:
        st.error(f"Database connection failed: {exc}")
        logger.exception("DB connection failed")
        st.stop()

    # ── Main tabs ──────────────────────────────────────────────────────────────
    tab1, tab2, tab3, tab4 = st.tabs([
        "📡 Live Feed",
        "🧠 Reasoning Trace",
        "✅ Action Queue",
        "⚠️ Recovery Log",
    ])

    with tab1:
        try:
            from ui.live_feed import render_live_feed
            render_live_feed(db_conn)
        except Exception as exc:
            st.error(f"Live Feed error: {exc}")
            logger.exception("Live Feed render failed")

    with tab2:
        try:
            from ui.reasoning_trace import render_reasoning_trace
            render_reasoning_trace(db_conn)
        except Exception as exc:
            st.error(f"Reasoning Trace error: {exc}")
            logger.exception("Reasoning Trace render failed")

    with tab3:
        try:
            from ui.action_queue import render_action_queue
            render_action_queue(db_conn, orchestrator)
        except Exception as exc:
            st.error(f"Action Queue error: {exc}")
            logger.exception("Action Queue render failed")

    with tab4:
        try:
            from ui.recovery_log import render_recovery_log
            render_recovery_log(db_conn)
        except Exception as exc:
            st.error(f"Recovery Log error: {exc}")
            logger.exception("Recovery Log render failed")

    # ── Footer ─────────────────────────────────────────────────────────────────
    st.markdown("---")
    st.caption(
        "⚠️ Not financial advice. For educational/demo purposes only. "
        "All trades are simulated paper trades."
    )

    # ── Auto-refresh every 2 seconds ──────────────────────────────────────────
    # Use a counter in session state to trigger reruns without infinite loop
    st.session_state["refresh_count"] += 1
    refresh_placeholder = st.empty()
    with refresh_placeholder:
        st.caption(f"Auto-refresh #{st.session_state['refresh_count']}")

    time.sleep(2)
    st.rerun()


if __name__ == "__main__":
    main()
