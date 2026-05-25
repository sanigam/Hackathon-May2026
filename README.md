# 🛡️ Portfolio Guardian

> An AI system that watches your stock watchlist around the clock, spots unusual events, figures out why they happened, and takes action — all while showing you its reasoning and asking for your approval when needed.

**Hackathon:** *Building Agents for Real-World Challenges*

---

## Quick Start

### 1. Activate the venv (Python 3.11)

```bash
source venv/bin/activate
```

### 2. Install dependencies

```bash
pip install -r requirements.txt
```

### 3. Configure environment

```bash
cp .env.example .env
```

Set **`GEMINI_API_KEY`** in `.env` — required for the agentic stack (ReAct + tools on all investigators and synthesis). Without it, the app still runs using rule-based fallbacks only.

All prompts live in [`prompts.py`](prompts.py) at the repo root — **one dedicated `SYSTEM_PROMPT_*` per agent** (tunable / fine-tunable independently). Registry: `AGENT_SYSTEM_PROMPTS` and `get_system_prompt(agent_id)`.

**Full agent capabilities (tools, I/O, policies):** see [`AGENTS.md`](AGENTS.md).

Leave the keys you don't use **empty** — placeholder strings like `your_key_here` are detected and ignored. `FRED_API_KEY` and `HF_TOKEN` are optional.

### 4. Launch

```bash
streamlit run app.py
```

The app opens at **http://localhost:8501**. The header banner confirms Gemini agentic ReAct is active, or warns if `GEMINI_API_KEY` is missing.

Run unit tests: `python -m unittest tests.test_react_loop -q`

---

## Demo Mode (no API keys needed)

Toggle **Mock Mode** in the sidebar to inject a pre-recorded NVDA spike event. The full 10-step loop runs with keyword-based analysis when no LLM key is configured.

---

## Architecture

```
DETECT → INVESTIGATE → DECIDE → APPROVE → EXECUTE → VERIFY → LEARN → repeat
```

10-step autonomous loop runs every 60 seconds (configurable via `TICK_SECONDS`).

### Agents
| Agent | Role |
|---|---|
| Anomaly Detector | Scans 7 signal types every tick |
| Market Investigator | Price, volume, peer comparison |
| Sentiment Investigator | News headlines, sentiment scoring |
| Risk Investigator | Position size, VaR, policy limits |
| Document Investigator | SEC EDGAR filings |
| Decision Agent | Synthesises findings → ActionPlan |
| Action Executor | Notion / Slack / GitHub / Paper broker |
| Recovery Controller | Circuit breakers, fallback chains |
| Reflection Agent | Writes lessons, updates baselines |

### UI Panes
1. **📡 Live Feed** — signals, anomalies, price chart
2. **🧠 Reasoning Trace** — agent thoughts in real time
3. **✅ Action Queue** — Approve / Reject pending plans
4. **⚠️ Recovery Log** — failures, fallbacks, circuit breakers

---

## Configuration

Edit `policies.yaml` to adjust:
- `watchlist` — tickers to monitor
- `position_limit_pct` — max % of portfolio in one stock
- `auto_execute_min_confidence` — confidence threshold for auto-execute
- `auto_execute_max_impact_usd` — dollar threshold for auto-execute
- `quiet_hours` — suppress alerts during these hours

---

## Data Sources (all free)

| Source | Purpose |
|---|---|
| yfinance | Primary price/volume data |
| Stooq | Fallback price data, pre-market gaps |
| SEC EDGAR | Company filings (8-K, 10-Q, 10-K) |
| FRED | VIX, interest rates |
| Yahoo/Google News RSS | News headlines |

---

## Disclaimer

⚠️ Not financial advice. Paper trading only — no real money ever moves.
