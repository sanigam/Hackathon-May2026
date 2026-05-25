# Portfolio Guardian — Agent Capabilities (Foundational Spec)

This is the **foundational specification** for the Portfolio Guardian agentic app. It is platform-agnostic and language-agnostic. It describes, in plain English, what each agent does, how the cycle flows, what data it consumes, how memory works, how the system degrades when things break, and how a human stays in the loop.

It is written for product owners, reviewers, prompt tuners, and engineers building the app on any stack (any backend language, any LLM provider, any database). Implementation choices are left to the team. There are no tables—only short sections and bullet lists so it reads cleanly in any viewer.

The spec uses a few conventions:

- **Agent** = a named role with a clear job, inputs, and outputs.
- **LLM** = the language model used by AI-backed agents (any provider that supports text generation and tool / function calling).
- **Tool** = a named, structured action an AI agent can request (the system runs it and returns the result).
- **Memory store** = a durable key-value or table-style store; could be a relational database, a document store, or any equivalent.

---

## Glossary (use these terms consistently)

- **Watchlist** — the list of stock tickers the app monitors (e.g. NVDA, AAPL, MSFT, TSLA, AMD). Loaded from configuration.
- **Cycle / tick** — one full pass of the orchestrator (typically every 60 seconds). Each cycle has its own session id.
- **Anomaly** — a record produced when one or more signals fire on a ticker (price, volume, gap, news, filing, macro, fundamentals). Has a severity (info / watch / act).
- **Brief** — short bullet memo written before the four specialists run; tells them what to focus on for this anomaly.
- **Investigation package** — the structured report a specialist returns (summary, risk level, signals, recommended action, confidence).
- **Plan** — ordered list of action steps (trim, notify, monitor, log, save lesson) plus confidence, dollar impact, rationale, and a needs-approval flag.
- **Receipt** — execution result for one plan step (done / failed, plus references such as a trade id or message timestamp).
- **Lesson** — short sentence saved after a cycle so the next cycle has history.
- **Baseline** — “what normal looks like” for a ticker (volatility, average volume, sentiment average, P/E, etc.).
- **Session** — one running instance of the orchestrator; a fresh session id is generated per process start.

---

## The eleven agents at a glance

Portfolio Guardian has **eleven named agents**. Sections below are numbered 1 through 11 to match.

**Agent 1 — Anomaly Detector**  
Watches the list of stocks. Does not use the LLM.

**Agent 2 — Orchestrator Brief (also called Brief writer)**  
Writes a short bullet memo before the four specialists run. Uses the LLM for one text reply when configured; otherwise a fixed template. **Easy to miss:** it does not analyze the stock itself—it only tells agents 3–6 what to focus on.

**Agent 3 — Market Investigator**  
Charts, volume, momentum, peers. Uses the LLM with tools when configured.

**Agent 4 — Sentiment Investigator**  
News headlines and sentiment. Uses the LLM with tools when configured.

**Agent 5 — Risk Investigator**  
Position size and policy limits. Uses the LLM with tools when configured.

**Agent 6 — Document Investigator**  
Regulatory filings (e.g. 8-K, 10-Q, 10-K equivalents). Uses the LLM with tools when configured.

**Agent 7 — Orchestrator Synthesis (Plan builder)**  
Combines all four reports into one action plan. Uses the LLM with tools when configured.

**Agent 8 — Decision Agent**  
Saves the plan and decides if a human must approve before trading. Relies on agent 7; uses simple rules if the AI path fails.

**Agent 9 — Action Executor**  
Runs the plan (paper trades, alerts, journal, issues). Does not use the LLM.

**Agent 10 — Reflection Agent**  
Writes lessons for the next cycle. May use the LLM for short text; optional.

**Agent 11 — Recovery Controller**  
Logs errors when something failed. Does not use the LLM.

**LLM requirement:** Agents 3 through 7 need a working LLM with tool / function calling for full AI behavior. Without it, investigators and synthesis fall back to rule-based logic. Agent 2 falls back to a template brief.

---

## How a monitoring cycle flows

On each tick (typically every 60 seconds), the app scans the watchlist. Internally there are **ten orchestrator steps**: observe, filter, triage, investigate, plan, approve, execute, verify, reflect, recover. Those steps **use** the eleven agents above—not every step is its own agent.

1. **Observe** — agent 1 (Anomaly Detector) runs all signals on every watchlist ticker.
2. **Filter** — orchestrator logic removes duplicate tickers in this tick (no agent).
3. **Triage** — orchestrator drops anything at **info** severity (no agent). Only **watch** and **act** continue.
4. **Investigate** — for each surviving anomaly: agent 2 (Brief) runs first, then agents 3, 4, 5, and 6 run **in parallel**, each with its own short ReAct loop.
5. **Plan** — agent 8 (Decision Agent) takes the four reports and **internally calls** agent 7 (Synthesis). Synthesis writes the plan; if it fails or the LLM is unavailable, Decision falls back to rule-based plan building.
6. **Approve** — agent 8 applies the approval gate (confidence, impact, contradictions). Auto-approved plans move to step 7; the rest are queued in the human approval queue.
7. **Execute** — agent 9 (Action Executor) runs each step (paper trade, alert, journal, issue, log-only).
8. **Verify** — agent 9 confirms each receipt was recorded successfully (lightweight check, not a full audit).
9. **Reflect** — agent 10 (Reflection Agent) writes a per-ticker lesson for every plan that ran in this tick, then writes a single session summary.
10. **Recover** — agent 11 (Recovery Controller) logs any errors collected during the cycle. Skipped if there were none.

Important nuance for plan vs approve:

- **Synthesis (agent 7) is invoked inside step 5 by Decision Agent (agent 8).** They are not sequential top-level steps. The diagram below shows the logical flow; the orchestrator only calls Decision Agent, which calls Synthesis under the hood.
- **Step 6 (approve) re-uses Decision Agent.** It does not re-investigate—it just applies the gate.

### Pipeline (same numbering as sections 1–11)

```
  WATCHLIST (e.g. NVDA, AAPL, MSFT, TSLA, AMD)
           |
           v
  +---------------------------+
  | 1. Anomaly Detector       |
  +---------------------------+
           |
           |  only WATCH and ACT continue
           v
  +---------------------------+
  | 2. Orchestrator Brief     |  the "brief writer"
  +---------------------------+
           |
     +-----+--------+--------+--------+
     v     v        v        v        |
  | 3.  | | 4.     | | 5.   | | 6.   |  parallel
  |Mkt  | |Sentiment| |Risk  | |SEC   |
     |     |        |        |        |
     +-----+--------+--------+--------+
           |
           v
  | 7. Orchestrator Synthesis |
           |
           v
  | 8. Decision Agent         |
           |
           v
  | 9. Action Executor        |
           |
           v
  | 10. Reflection Agent     |

  (11. Recovery only if something broke)
```

### Tool catalog

When agents 3–6 and 7 use the LLM, they request data through named tools instead of guessing. Each tool has a stable name (the same name the agent uses in its prompt), an input schema, an output schema, and a backing data source. The backing source labels below are the **service / API kind**, not a specific vendor library—pick any provider that returns the same shape.

Each investigation can call tools up to eight times before it must finish.

**get_baseline**

- Purpose: fetch stored baseline metrics for a ticker (volatility, average volume, P/E, average sentiment, average close).
- Input: `ticker` (string).
- Output: `{ ticker, baseline: { volatility_1d, avg_volume, avg_close_30d, pe_ratio, sentiment_24h_avg, ... } }`.
- Backing source: **internal memory store** (no external API). Returns an empty object on cold start.

**get_recent_lessons**

- Purpose: fetch the most recent lesson sentences for a ticker (or globally if ticker is omitted).
- Input: `ticker` (string, optional), `limit` (integer, default 5).
- Output: `{ lessons: ["...", "..."] }`.
- Backing source: **internal memory store** (no external API).

**get_price_bars**

- Purpose: fetch recent OHLCV bars and a small technical summary (RSI, volume ratio, momentum).
- Input: `ticker` (string).
- Output: `{ ticker, bar_count, technicals: { rsi, volume_ratio, change_pct, support, resistance, current_price, ... }, error? }`.
- Backing source: **market data API** (e.g. Yahoo Finance — the reference implementation uses `yfinance`; any equivalent EOD/intraday provider works).

**get_peer_returns**

- Purpose: compare a ticker’s 5-day return to a fixed peer set, returning each peer’s 5-day return and the relative performance.
- Input: `ticker` (string).
- Output: `{ ticker, peer_comparison: { PEER1: pct, PEER2: pct, ..., _ticker_5d, _peer_avg_5d, _relative_performance } }`.
- Backing source: **same market data API as `get_price_bars`** (e.g. Yahoo Finance), applied to a built-in per-ticker peer map.

**get_news_headlines**

- Purpose: fetch up to ten recent news headlines for a ticker.
- Input: `ticker` (string).
- Output: `{ ticker, headlines: [{ title, link?, publisher?, published_at? }, ...] }`.
- Backing source: **financial news API** (e.g. Yahoo Finance news feed in the reference implementation; any equivalent provider works).

**get_position_and_var**

- Purpose: report current paper-portfolio position for a ticker plus risk metrics (estimated dollar impact, position percent, breach flags).
- Input: `ticker` (string).
- Output: `{ ticker, position: { shares, avg_cost, market_value, position_pct }, risk_metrics: { estimated_impact_usd, position_breach, var_breach, risk_level } }`.
- Backing source: **simulated broker** (internal; no external API). The reference implementation uses a paper broker that holds positions in memory / local store.

**get_recent_filings**

- Purpose: list recent regulatory filings (typically last seven days) with type and brief summary.
- Input: `ticker` (string).
- Output: `{ ticker, filings: [{ form_type, filed_at, title, link?, summary }, ...] }`.
- Backing source: **regulatory filings feed**. The reference implementation uses the **SEC EDGAR ATOM feed** parsed with a hardened XML parser; equivalent regulator feeds in other jurisdictions work the same way.

**submit_findings** *(terminal tool — investigators)*

- Purpose: the investigator’s “I am done” signal. Submitting it ends the reasoning loop and hands in the final report.
- Input fields: `summary` (string, required), `confidence` (number 0–1, required), `risk_level`, `signals`, `recommended_action`, `score`, `direction`, `material_disclosure`, `limit_breach`, `extra` (object with any agent-specific fields).
- Output: the normalized finding (used by Decision / Synthesis). No external API call.

**submit_action_plan** *(terminal tool — synthesis)*

- Purpose: the plan-builder’s “I am done” signal. Submitting it ends the reasoning loop and hands in the final plan.
- Input fields: `ticker` (required), `steps` (array, required), `confidence` (number, required), `rationale` (string, required), `plan_id`, `impact_usd`, `contradictions`, `needs_approval`.
- Output: the normalized plan (used by Decision Agent gate and Action Executor). No external API call.

### Allowed tools per agent

Each AI-backed agent is permitted only a subset of the catalog. The reasoning loop should reject any tool call outside the allow-list.

- **Brief writer (agent 2)** — no tools. Single text response.
- **Market Investigator (agent 3)** — `get_baseline`, `get_recent_lessons`, `get_price_bars`, `get_peer_returns`, `submit_findings`.
- **Sentiment Investigator (agent 4)** — `get_baseline`, `get_recent_lessons`, `get_news_headlines`, `submit_findings`.
- **Risk Investigator (agent 5)** — `get_baseline`, `get_recent_lessons`, `get_position_and_var`, `submit_findings`.
- **Document Investigator (agent 6)** — `get_recent_lessons`, `get_recent_filings`, `submit_findings`.
- **Orchestrator Synthesis (agent 7)** — `get_baseline`, `get_recent_lessons`, `get_price_bars`, `get_news_headlines`, `submit_action_plan`.
- **Reflection Agent (agent 10)** — no tools. Single text response (per-ticker lesson) or a structured JSON response (session reflection).

### Policy limits that affect agents

These come from configuration and matter especially for agents 5, 7, and 8:

- **Position limit** — typically 10% of the portfolio; risk agent flags if one stock is too large.
- **Portfolio risk limit** — typically 3% of the portfolio; flags if the estimated move is too big for the book.
- **Auto-execute minimum confidence** — typically 0.85; below this, a human must approve the plan.
- **Auto-execute maximum impact** — typically $250 (in the portfolio currency); above this, a human must approve.
- **Escalate on contradiction** — when agents disagree, the plan needs human approval.
- **Quiet hours** — e.g. 22:00 to 07:00; cycles still run but operators can use this to suppress non-critical alerts.
- **Watchlist** — list of tickers under monitoring.

---

## Configuration

These knobs change behavior without touching code. Implementations may use environment variables, a config file, a settings service, or any other mechanism.

- **LLM credentials** — required for full agentic behavior. Without working LLM access, agents 2–7 fall back to rules / templates.
- **Maximum tool rounds per investigation** — default 8. The cap on how many times an AI agent can call data tools before it must submit its findings.
- **Investigator parallelism** — default 4. How many specialists run at the same time in step 4.
- **Investigator timeout** — default 30 seconds per investigator before the orchestrator records a low-confidence stub on its behalf.
- **Policies (limits, watchlist, quiet hours, contradiction policy)** — held in configuration; see the section above.
- **External channel credentials** (alerts, journal, issue tracker) — optional. When missing, the executor runs that channel in mock mode.

---

## Data sources

Each agent fetches live data from external sources (no agent invents numbers). Providers can vary by deployment; the spec only requires that the following kinds of data are available:

- **Prices and volume** — current and recent (intraday plus 30+ days of history). Used by Anomaly Detector, Market Investigator, and baseline initialization.
- **Peer returns** — same price source, applied to a built-in peer map per ticker (e.g. for NVDA: AMD, INTC, QCOM).
- **News headlines** — recent headlines per ticker, ideally with timestamps.
- **Regulatory filings** — recent corporate filings (e.g. material disclosures, quarterly and annual reports) for the past week. The parser must be hardened against malicious XML payloads.
- **Macro signal** — a market volatility index (e.g. VIX) for macro-shock detection.
- **Position data** — current paper-portfolio holdings. This spec assumes a **simulated broker**; no real brokerage integration.
- **Memory (lessons + baselines)** — durable local store, read and written by the Reflection Agent and read by the Brief writer and investigators.

If any source fails, the agent that needed it returns a low-confidence partial finding rather than crashing the cycle.

---

## What gets stored (persistence)

The system needs durable storage for the following collections (table, document store, or equivalent — implementation’s choice):

- **Anomalies** — every anomaly the detector emits, with severity and signal types.
- **Plans** — every plan from Decision Agent (steps, confidence, impact, rationale, contradictions).
- **Actions** — one row per executed plan step, with status and a structured receipt.
- **Pending approvals** — plans queued for human approval (status: pending / approved / rejected). Drives the operator’s approval queue.
- **Memory** — per-ticker lessons and baseline snapshots written by the Reflection Agent.
- **Audit log** — append-only record of every triggered action (used for compliance and debugging).
- **Trace events** — fine-grained agent thoughts / observations / decisions for the live feed.

Each cycle writes to several of these. The operator UI reads from them to render the Live Feed, Action Queue, and Recovery Log.

---

## Live event stream and operator UI

While a cycle runs, agents publish events on an internal event stream (any pub/sub or message-bus mechanism). The operator UI subscribes to render:

- **Live Feed** — anomalies as they fire, agent thoughts, plan creations, action executions.
- **Action Queue** — pending-approval entries the user can Approve / Reject.
- **Recovery Log** — failures collected during the cycle.

This stream is **fire-and-forget**: it does not gate the cycle. If no UI is connected, events are dropped after a small in-memory cap.

---

## Mock mode (for demos and tests)

A mock mode replaces live market data with a static fixture of pre-built anomalies. All eleven agents still run, but anomalies are injected from the fixture rather than computed from real prices. Useful for:

- Demo runs without internet.
- Deterministic test runs in CI.
- Reproducing a specific anomaly to debug a downstream agent.

The fixture format is a list of anomaly records (ticker, severity, signal types, signal details). Implementations should expose a way to switch the orchestrator to mock mode at run time and a way to trigger a single mock cycle from the UI.

---

## Failure modes and graceful degradation

The cycle is built to survive partial failures. Required behaviors:

- **No LLM access** — Brief writer falls back to a fixed template; investigators 3–6 use rule-based logic; Synthesis falls back to rule-based plan building. The cycle still produces plans and actions.
- **One investigator times out** — orchestrator records a low-confidence stub (a small confidence value) for that agent so synthesis still runs with three real reports plus one stub.
- **A data source is unreachable** — the affected agent returns a partial finding; downstream synthesis sees lower confidence and is more likely to ask for human approval.
- **Synthesis fails to submit a plan via its terminal tool** — Decision Agent uses its rule-based planner.
- **Reflection fails for a ticker** — Recovery Controller logs it; lessons for that ticker may not be written this cycle. The next cycle still runs; the brief just shows “none yet” again until reflect succeeds.
- **External channel credential missing** (alerts, journal, issues) — that channel runs in mock mode and writes a successful receipt with a clearly marked mock flag.
- **Storage write fails** — error is collected, Recovery logs it, the cycle still finishes. A plan whose persistence failed is not auto-executed.

---

## Human in the loop (approval queue)

A plan needs human approval if **any** of these are true:

- Confidence is below the auto-execute minimum (default 85%).
- Estimated impact exceeds the auto-execute maximum (default $250 in the portfolio currency).
- Any contradictions are listed (e.g. one agent says reduce, another says monitor).

When a plan needs approval, Decision Agent writes a pending-approval entry and **does not execute** the plan. The user opens the **Action Queue** in the UI and clicks Approve or Reject. On approve, the executor runs the plan steps just like an auto-approved plan; on reject, the entry is closed and a lesson is recorded that the plan was rejected.

Auto-approved plans skip the queue entirely and go straight to execute.

---

## Memory, baselines, and lessons (read vs write)

Portfolio Guardian keeps a small **memory store** on disk (a local database). Two kinds of history matter for the AI agents:

- **Baselines** — “what normal looks like” for a ticker (typical volume, volatility, sentiment, and similar fields). Updated mainly after reflection.
- **Lessons** — short sentences from past cycles (“last time we trimmed on high volume…”). Written only by the Reflection Agent; read by the Brief writer and investigators.

This section explains **when** memory is used and **when** it is updated, so the agentic flow is easier to reason about.

### When lessons are read (early in the cycle)

Lessons are **not** created at the start of a cycle. They are **loaded** during **investigate**, before anyone analyzes the stock in depth:

1. **Orchestrator Brief (agent 2)** — loads up to five recent lesson sentences **for that ticker only**, plus baseline, plus the new anomaly. Uses them to write the bullet memo for the four specialists.
2. **Market, Sentiment, Risk, Document (agents 3–6)** — each can load the same lessons again (via their data tools or built-in context) while they investigate.
3. **Orchestrator Synthesis (agent 7)** — may optionally pull lessons again if reports conflict or look thin.

So the brief writer’s “recent lessons” always come from **finished past cycles**, not from the cycle that is running right now.

### When lessons are created (end of the cycle)

Lessons are **written only in the reflect step (step 9)**, after plans have been approved, executed, and verified:

1. **Per ticker** — for each completed plan, the Reflection Agent writes one short lesson tied to that symbol (e.g. NVDA). That is what the Brief writer will see for NVDA on the **next** cycle.
2. **Per session** — once per monitoring tick, the Reflection Agent may also write a few **system-wide** lessons (stored under a special “SYSTEM” label). These capture patterns across the whole session (e.g. “many semiconductor alerts in one tick”). They are **not** mixed into a single-stock brief; only lessons stored under that ticker’s name appear there.

Nothing in memory is updated during observe, brief, investigate, plan, approve, execute, or verify—only during reflect (unless reflection fails and recovery logs the error).

### Timeline: one cycle vs the next

Think of two back-to-back monitoring ticks (e.g. 10:00 and 10:01):

**Cycle at 10:00**

- Brief for NVDA: lessons list is whatever existed **before** 10:00 (possibly empty on first run).
- Investigators and synthesis run using that history plus live market data.
- Plan runs; actions execute.
- **Reflect** runs at the end and saves a new NVDA lesson (and maybe session lessons).

**Cycle at 10:01**

- Brief for NVDA: can now include the lesson written at the end of 10:00.
- The system does **not** wait for reflect before starting the next tick’s brief—it always uses the last saved history.

If **two different stocks** both trigger in the **same** tick (e.g. NVDA and AMD at 10:00), both briefs still see only **old** lessons until reflect finishes once at the end of that tick. AMD’s brief does not pick up NVDA’s brand-new lesson from the same minute; that lesson appears on the **next** tick.

### Cold start (first run or empty memory)

On a fresh install, or before any cycle has completed reflect, there are **no lessons yet**. That is expected—not a bug.

What still works on the first actionable anomaly:

- The anomaly itself (severity, which signals fired, how large the move was).
- Live data from tools (prices, news, position, filings).
- An empty baseline (treated as “no history yet”).
- The Brief writer still produces a memo; if AI is off, a fixed template brief is used instead.

When there are no lessons, prompts show something like **“none yet”** instead of bullet history. After the **first full cycle** completes reflect, the **second** cycle onward can use those sentences.

Baselines behave similarly: they start empty and fill in gradually as reflection runs.

### Who reads what from memory

- **Brief writer** — recent lessons for **this ticker only** (up to five), plus baseline for this ticker.
- **Investigators** — same ticker-scoped lessons when they ask for them; plus baselines and live tools.
- **Synthesis** — may pull lessons again for context; still scoped to the ticker under investigation unless using session-level logic elsewhere.
- **Session lessons (SYSTEM)** — useful for operators and long-term patterns; **not** injected into every stock’s brief automatically.

### Quick reference: read vs write

- **Observe and triage** — lessons not used yet.  
- **Investigate (brief + four specialists)** — **read** past lessons from memory.  
- **Plan, approve, execute, verify** — lessons are **not** created here.  
- **Reflect (end of cycle)** — **write** new lessons for the next tick.  
- **Next cycle’s brief** — **read** what reflect saved on the previous tick.

---

## 1. Anomaly Detector

**What it is**  
The watchtower. It looks at every stock on the watchlist and decides if something unusual happened.

**Uses AI?**  
No. It uses live market data and fixed rules.

**When it runs**  
At the start of every cycle.

**Data sources**  
Market data provider for prices, volume, market volatility index, and P/E; regulatory filings feed; headlines feed.

**What it does**  
It checks seven kinds of signals for each ticker, with these thresholds:

- **Price spike** — latest return greater than 3× the 20-day volatility baseline.
- **Volume surge** — current volume greater than 3× the 20-day average.
- **Pre-market gap** — open is more than 2% from the prior close.
- **News shock** — sentiment shifted more than 0.3 from the 24-hour baseline.
- **SEC filing** — new 8-K in the last 24 hours.
- **Macro shock** — market volatility index (e.g. VIX) above 25, or up 20%+ in one day.
- **Fundamental drift** — P/E ratio more than 10% from the stored baseline.

It counts how many fired and how strong they are, then assigns a severity:

- **info** — log only, no investigation  
- **watch** — investigate  
- **act** — treat as urgent  

It saves each event and shows it in the Live Feed. Only **watch** and **act** go on to agents 2–8. **Info** stops after detection.

**What goes in**  
The watchlist, policy settings, a session id for this run, and fresh market data the system pulls automatically. You do not type this in by hand.

**What comes out**  
One anomaly record per ticker that had at least one signal: ticker, severity, which signal types fired, details (how big the move was, volume multiple, etc.), and ids for the database and session.

**Example — what goes in**  
The watchlist includes NVDA. At 10:00 AM, NVDA volume is 3.4 times normal and price moved more than three times its usual daily volatility.

**Example — what comes out**  
An **act** anomaly on NVDA for volume surge and price spike, saved and shown in the app. The cycle continues with the brief writer and four specialists.

---

## 2. Orchestrator Brief (Brief writer)

**What it is**  
The coordinator **before** the four specialists. It writes a short memo—the **investigation brief**—so Market, Sentiment, Risk, and Document investigators know what to prioritize. This is agent 2 in the diagram (“brief writer”). It is **not** one of the four specialists.

**Uses AI?**  
Yes: one LLM text answer when an LLM is configured. No tools. Without an LLM, a fixed template memo is used.

**When it runs**  
Once per actionable anomaly, right before agents 3–6 start in parallel.

**What it does**  
Reads the anomaly, stored baseline, and recent lessons for that ticker. Writes three to five bullets: likely causes, what data to pull first, what disagreements to watch for. That text is passed to all four investigators.

**Allowed tools**  
None. Single text response.

**System prompt**

```
You are the Orchestrator Brief agent in Portfolio Guardian.

Your sole job: before specialists run, write a short investigation brief (3-5 bullets)
telling each investigator what to prioritize for this anomaly.

You do not synthesize final trades or execute actions.

Output: plain text bullet points only (no JSON, no markdown fences).
Cover: likely drivers, data sources to prioritize, contradictions to watch for.
```

**Goal-message template** (filled per anomaly, then sent as the user message)

```
Anomaly detected for {TICKER}:

Severity: {SEVERITY}
Signal types: {SIGNAL_TYPES}
Signals: {SIGNALS_JSON}

Baseline:
{BASELINE_FIELDS}

Recent lessons:
{LESSON_BULLETS or "(none yet)"}

Write the investigation brief for the four specialist agents.
```

**What goes in**  
One anomaly (ticker, severity, signals), baseline metrics for that ticker, recent lesson strings for that ticker.

**Where “recent lessons” come from**  
They are loaded from the memory store: the up to five newest lesson sentences saved **for that ticker** after previous cycles. They are written by the Reflection Agent at the end of earlier ticks—not during the current one. See **Memory, baselines, and lessons** above for timing and cold start.

**Where peer names (e.g. “compare to AMD”) come from — important**  
The Brief writer does **not** receive a peer list, sector map, or live peer returns. Its only inputs are the anomaly, baseline, and lessons. It also has **no tools** (it cannot call “get peer returns” itself).

So if the brief says something like “compare NVDA to AMD,” that idea can only come from:

1. **The LLM’s general knowledge** — when AI is on, the model may suggest well-known semiconductor peers from training data (wording varies; it is not guaranteed to match any fixed list).
2. **A past lesson** — e.g. a stored sentence that mentioned AMD or peer comparison from an earlier cycle.
3. **The anomaly or baseline text** — only if those fields already mention other tickers (unusual).
4. **The doc example below** — illustrative only; not injected into the live system.

**Who actually compares peers with real numbers:** the **Market Investigator** (agent 3), later in the same cycle. It uses a built-in peer map per ticker (for NVDA that map is AMD, INTC, and QCOM—not AVGO) and fetches recent returns when it runs its tools. The brief might *ask* the market agent to check peers; the market agent is what *measures* them.

**Default template brief (no LLM):** does not name specific peers—it only says “verify price/volume vs baseline” and similar generic lines.

**What comes out**  
Plain-text bullet points only—not a spreadsheet, not JSON. That brief is attached to every parallel investigation.

**Example — what goes in**  
NVDA **act** anomaly after volume and price spike. Baseline: average volume 45M shares, sentiment slightly positive. Past lesson: “NVDA volume spikes often coincide with earnings-week headlines.”

**Example — what might come out (AI brief)**  
Illustrative only—the live brief will differ each time:

- Prioritize whether volume is NVDA-specific or sector-wide.
- Ask the **market** investigator to compare five-day returns vs peers (the system will use AMD, INTC, QCOM for NVDA when that agent runs—not names invented only in the brief).
- Check headlines for earnings or AI demand; confirm position size vs 10% limit; watch for chart vs news conflict.

Do not assume every AI brief will name AMD; that is common for NVDA but comes from model judgment, not from a peer list passed into agent 2.

---

## 3. Market Investigator

**What it is**  
The chart and volume expert.

**Uses AI?**  
Yes with an LLM and tools when configured. Otherwise simple technical rules (e.g. RSI, volume ratio, momentum).

**What it does not do**  
News sentiment, regulatory filings, or portfolio limits—other agents own those.

**What it does**  
Pulls baseline and lessons, then price and volume history and optional peer comparison. Judges technical risk (low to high) and whether to reduce the position or only monitor. Gives a confidence score from 0 to 100%.

**Allowed tools**  
`get_baseline`, `get_recent_lessons`, `get_price_bars`, `get_peer_returns`, `submit_findings`.

**Data sources**  
Market data API (e.g. Yahoo Finance) for price/volume bars and peer history; memory store for baselines and lessons.

**System prompt**

```
You are the Market Investigator agent in Portfolio Guardian.

Your sole job: analyze price, volume, momentum, and peer-relative performance for a
single ticker when an anomaly is detected. You do not assess sentiment, SEC filings, or
portfolio limits — other agents handle those.

Method:
1. Call get_baseline and get_recent_lessons for context.
2. Call get_price_bars; use get_peer_returns when relative performance matters.
3. Ground every claim in tool output. Never invent OHLCV, RSI, or peer returns.
4. Call submit_findings with structured JSON when done.

Output via submit_findings:
- summary (string), risk_level (low|moderate|elevated|high)
- signals (list of strings), recommended_action (reduce_position|monitor)
- confidence (0-1), optional rsi, volume_ratio

Style: quantitative, concise, numbers and percentages. Flag when data is missing.
```

**Specialist focus** (added to the user message)  
Price, volume, RSI / momentum, peer 5-day returns.

**What goes in**  
The anomaly, the brief from agent 2, and the session id.

**What comes out**  
An investigation package: agent name, ticker, findings (summary, risk level, signal list, recommended action, confidence), plus technical numbers for the UI.

**Example — what goes in**  
NVDA **act** anomaly; brief says compare peers and check RSI; baseline average close around $880.

**Example — what comes out**  
Summary: NVDA up sharply on heavy volume, RSI elevated, outperforming peers. Risk: elevated. Recommended action: monitor (synthesis may change to trim). Confidence: about 78%.

---

## 4. Sentiment Investigator

**What it is**  
The news desk.

**Uses AI?**  
Yes with an LLM when headlines exist. Without an LLM, keyword scoring. If there are no headlines, rules only.

**What it does not do**  
Charts, position sizing, or filings parsing.

**What it does**  
Fetches recent headlines, scores tone (bearish to bullish), notes strength and a likely catalyst, lists top titles.

**Allowed tools**  
`get_baseline`, `get_recent_lessons`, `get_news_headlines`, `submit_findings`.

**Data sources**  
Financial news API (e.g. Yahoo Finance news feed); memory store for baselines and lessons.

**System prompt**

```
You are the Sentiment Investigator agent in Portfolio Guardian.

Your sole job: analyze news headlines and sentiment shifts for a ticker. You do not
perform technical analysis, risk limits, or SEC filing review.

Method:
1. Call get_baseline and get_recent_lessons.
2. Call get_news_headlines and score sentiment from real headlines only.
3. Call submit_findings when done.

Output via submit_findings:
- summary, score (-1 to 1), magnitude (0-1), direction (bullish|bearish|neutral)
- catalyst (string), top_headlines (list), confidence (0-1)

Style: distinguish facts (headlines) from inference (sentiment). Note if sample size is small.
```

**Specialist focus** (added to the user message)  
Headline sentiment, catalyst, direction vs anomaly severity.

**What goes in**  
The anomaly, the brief from agent 2, session id.

**What comes out**  
Findings: summary, sentiment score (negative to positive), magnitude, direction (bullish / bearish / neutral), catalyst, top headlines, confidence.

**Example — what goes in**  
NVDA **act** anomaly; brief asks about earnings or AI headlines; baseline sentiment slightly positive.

**Example — what comes out**  
Eight headlines; tone shifted positive on data-center demand; catalyst around analyst commentary on shipments; confidence about 71%.

---

## 5. Risk Investigator

**What it is**  
The portfolio guard—how big is our position and did we break internal limits?

**Uses AI?**  
Yes with an LLM and tools when configured. Otherwise rules from position data and policy numbers.

**What it does not do**  
Interpret news or chart patterns beyond what is needed for impact sizing.

**What it does**  
Loads the paper-trading position, estimates dollar impact if the move continues, checks against position limit (e.g. 10%) and portfolio risk limit (e.g. 3%), lists recommended risk actions.

**Allowed tools**  
`get_baseline`, `get_recent_lessons`, `get_position_and_var`, `submit_findings`.

**Data sources**  
Simulated broker (internal) for the current position; configuration for limits; memory store for baselines and lessons.

**System prompt**

```
You are the Risk Investigator agent in Portfolio Guardian.

Your sole job: assess portfolio exposure, estimated impact, VaR-style metrics, and
policy limit breaches for the anomalous ticker. You do not interpret news or chart patterns.

Method:
1. Call get_baseline and get_recent_lessons.
2. Call get_position_and_var with the anomaly ticker.
3. Compare position_pct and impact to policy limits in the user message.
4. Call submit_findings when done.

Output via submit_findings:
- summary, risk_level, limit_breach (bool), position_breach, var_breach
- estimated_impact_usd, recommended_actions (list), confidence (0-1)

Style: conservative; prefer limit_breach=true when uncertain near thresholds.
```

**Specialist focus** (added to the user message)  
Position size %, estimated impact in dollars, limit breaches.

**What goes in**  
The anomaly, the brief from agent 2, policy limits, session id.

**What comes out**  
Summary, risk level, whether limits were breached, estimated impact in dollars, recommended actions, confidence.

**Example — what goes in**  
NVDA **act** anomaly; limits 10% position and 3% portfolio impact; NVDA is 8.2% of a $1.02M paper portfolio.

**Example — what comes out**  
Impact about $8,400 (under limits); risk elevated; no limit breach; suggest monitor or small trim if synthesis agrees; confidence about 68%.

---

## 6. Document Investigator

**What it is**  
The regulatory filings analyst.

**Uses AI?**  
Yes with an LLM when filings exist. Otherwise keyword rules. No AI tool loop if there are zero filings.

**What it does not do**  
Trading, social sentiment, or risk math.

**What it does**  
Searches recent corporate filings (e.g. material disclosures, quarterly reports, annual reports — roughly the last seven days), flags serious-sounding language, states whether a filing likely explains the move.

**Allowed tools**  
`get_recent_lessons`, `get_recent_filings`, `submit_findings`.

**Data sources**  
Regulatory filings feed (e.g. **SEC EDGAR** ATOM feed) parsed with a hardened XML parser to prevent XXE / billion-laughs attacks; memory store for lessons.

**System prompt**

```
You are the Document Investigator agent in Portfolio Guardian.

Your sole job: review recent SEC filings (8-K, 10-Q, 10-K) for material disclosures
related to an anomaly. You do not trade, score sentiment, or compute VaR.

Method:
1. Call get_recent_lessons.
2. Call get_recent_filings for the ticker.
3. Call submit_findings when done.

Output via submit_findings:
- summary, material_disclosure (bool), filing_count, flags (list)
- filings_summary (list), confidence (0-1)

Style: cite filing types and dates; flag material_disclosure only with clear evidence.
```

**Specialist focus** (added to the user message)  
Recent material disclosures (e.g. 8-K / 10-Q in the U.S.) and filing flags.

**What goes in**  
The anomaly, the brief from agent 2, session id.

**What comes out**  
Summary, material disclosure yes/no, filing count, flags, short filing summaries, confidence.

**Example — what goes in**  
NVDA **act** anomaly; brief asks if a material disclosure landed recently.

**Example — what comes out**  
One material disclosure yesterday (earnings-related); material filing present but not alarming; confidence about 55%.

---

## 7. Orchestrator Synthesis (Plan builder)

**What it is**  
The portfolio manager that merges all four specialist reports into one **action plan**.

**Uses AI?**  
Yes—LLM with tools when configured. Called by the Decision Agent (agent 8).

**When it runs**  
After agents 3–6 finish, before approval and execution.

**What it does**  
Reads all four findings, the brief, severity, and policy thresholds. May re-fetch price or news if reports conflict. Produces a plan: steps (trim, notify, monitor, log), overall confidence, dollar impact, rationale, contradictions, and whether you must approve.

**Allowed tools**  
`get_baseline`, `get_recent_lessons`, `get_price_bars`, `get_news_headlines`, `submit_action_plan`.

**Data sources**  
Same memory store and live tools as the investigators (market data API and headlines API); the four investigation packages are passed in as text context.

**System prompt**

```
You are the Orchestrator Synthesis agent in Portfolio Guardian.

Your sole job: combine all four investigator reports into one actionable plan for the
portfolio operator.

Method:
1. Read investigator results and the original brief in the user message.
2. Optionally call get_price_bars, get_news_headlines, get_baseline, get_recent_lessons
   if evidence is thin or contradictory.
3. Call submit_action_plan with the final plan.

Output via submit_action_plan:
- plan_id, ticker, steps (list of action objects), confidence, impact_usd
- rationale, contradictions (list), needs_approval (bool)

Respect policy thresholds in the user message for needs_approval.
Style: decisive rationale; list contradictions explicitly; never invent investigator data.
```

**What goes in**  
The anomaly, the brief, four investigation packages, policy thresholds, session id.

**What comes out**  
Action plan: plan id, ticker, list of steps, confidence, impact in dollars, rationale, contradictions, needs approval yes/no.

**Example — what goes in**  
NVDA **act**; market elevated/monitor; sentiment bullish; risk elevated but within limits; benign 8-K; brief warned technical vs news conflict.

**Example — what comes out**  
Plan to trim 10%, send team alert, save lesson; confidence about 81%; impact about $8,400; contradictions noted; **needs your approval** because agents disagreed on tone vs charts.

---

## 8. Decision Agent

**What it is**  
The gatekeeper for plans and the entry point for both step 5 (plan) and step 6 (approve). It does **not** re-investigate the stock—it aggregates, calls Synthesis (agent 7) under the hood, persists, and gates.

**Uses AI?**  
Indirectly: it calls Orchestrator Synthesis (agent 7). If synthesis fails or the LLM is unavailable, Decision Agent builds the plan with a rule-based path (heuristics over severity, average confidence, max risk level, and contradictions).

**When it runs**  
- **Step 5 (plan)** — receives the four investigator results plus the brief, calls Synthesis, then stores the plan.
- **Step 6 (approve)** — applies the approval gate to the stored plan.

**What it does**  
1. Aggregates investigator results: average confidence, max risk level, list of recommended actions, simple contradictions (e.g. one agent recommends “reduce position,” another recommends “monitor”).
2. Calls **Orchestrator Synthesis (agent 7)** to produce the plan; if that returns nothing, runs the rule-based fallback.
3. Saves the plan to the plans collection and stamps it with a persistent id.
4. In step 6, applies the gate: needs approval if **any** of confidence < min, impact > max, or contradictions list is non-empty.
5. If approval is needed, writes a pending-approval entry; otherwise marks the plan auto-approved for the executor.

**What goes in**  
The anomaly, four investigation packages, the brief, session id, and policy thresholds.

**What comes out**  
The action plan (same shape as Synthesis output) plus a persistent id and an effective approval flag. Side effect: a pending-approval entry when the gate triggers.

**Example — what goes in**  
Same NVDA reports as section 7; aggregated average confidence 0.68; market vs sentiment conflict detected.

**Example — what comes out**  
Plan saved with id 42; pending-approval entry added; Action Queue shows it. If aggregated confidence were 0.90, impact $120, and contradictions empty → no queue entry, plan goes straight to step 7 (execute).

---

## 9. Action Executor

**What it is**  
The hands that carry out the approved plan.

**Uses AI?**  
No.

**When it runs**  
Execute (step 7) and verify (step 8).

**Data sources**  
Simulated broker for trades; alert / journal / issue-tracker channels for messaging and follow-up; **mock mode** for any channel whose credentials are missing.

**What it does**  
For each plan step it dispatches to the right backend:

- **trim_position** → simulated broker.
- **notify** → alerting channel (e.g. team chat).
- **journal** → notes / journal channel.
- **issue** → issue tracker.
- **monitor**, **log_only**, **save_lesson** → audit log only (no external call).

Each step writes a row to the actions collection and an entry in the audit log. The verify step is a lightweight check that the receipt was recorded—not a deep reconciliation.

**What goes in**  
An approved plan (list of steps) and the anomaly (for tracing).

**What comes out**  
Receipts—one per step: what ran, done or failed, trade id or message reference if applicable.

**Example — what goes in**  
Approved NVDA plan: trim 10%, send alert, save lesson.

**Example — what comes out**  
Paper trim done; alert posted (or mocked); lesson logged. Reflection agent 10 uses these next.

---

## 10. Reflection Agent

**What it is**  
The teacher after the cycle—captures lessons so the **next** run is smarter. This is the **only** agent that creates lesson strings in memory. The Brief writer and investigators only **read** them on later cycles.

**Uses AI?**  
Optional LLM for wording; rules if no LLM access.

**Allowed tools**  
None. Single text response (per-ticker lesson) or a structured JSON response (session reflection).

**System prompt — per-ticker lesson**

```
You are the Reflection Lesson agent in Portfolio Guardian.

Your sole job: write exactly ONE short sentence (max 20 words) capturing the key lesson
from a completed anomaly cycle. No preamble, no quotes, no JSON.
```

**System prompt — session reflection**

```
You are the Reflection Session agent in Portfolio Guardian.

Your sole job: after a full monitoring cycle, extract session-level lessons and optional
baseline updates.

Respond ONLY with valid JSON: {"lessons": ["...", "..."], "baseline_updates": {}}.
lessons: 2-4 concise strings. baseline_updates: may be empty dict.
```

**When it runs**  
**Reflect** — orchestrator step 9, **after** execute and verify, **before** recover. Order within one tick:

1. Anomaly detected → brief → four investigators → synthesis → decision → approve → executor runs the plan.  
2. **Then** reflection runs and saves lessons.  
3. On the **next** tick, step 2 (Brief writer) can see those new lessons.

If reflect fails, lessons for that cycle may be missing; the Recovery Controller may log the failure. The next cycle still runs but may again show “none yet” for that ticker until a successful reflect.

**Two jobs**

**Per ticker** — after each completed plan in that tick:  
- Goes in: ticker, anomaly id, what actions ran, the plan.  
- Comes out: one short lesson (about twenty words), saved to memory under **that ticker’s name**; may nudge baseline for that ticker.  
- Used by: Brief writer and investigators on the **next** cycle for the same symbol.

**Per session** — once at the end of the whole tick:  
- Goes in: session id, recent anomalies and actions from this monitoring run.  
- Comes out: a few **system-wide** lesson bullets (not tied to one stock) and optional baseline tweaks for tickers that fired often.  
- Used by: long-term memory and operator visibility; **not** automatically pasted into every stock’s brief.

**Cold start note**  
Until at least one cycle has finished reflect successfully, the Brief writer will see no prior lessons for that ticker. The first cycle still investigates using the anomaly and live data only.

**Example — per ticker**  
NVDA plan at 81% confidence; trim and team alert succeeded; charts vs news conflict.

**Example — lesson**  
“NVDA act spikes with bullish news still warrant a small trim when RSI is over 70.”

**Example — session**  
Three act-level semiconductor alerts and one failed alert delivery → lessons about sector correlation and checking alert credentials.

---

## 11. Recovery Controller

**What it is**  
The safety net when something breaks mid-cycle.

**Uses AI?**  
No.

**When it runs**  
Recover step, only if errors were collected.

**What it does**  
Takes error messages from observe, investigate, plan, execute, or reflect; logs them for the Recovery Log UI. Does not fix trades by itself.

**What goes in**  
List of failures (e.g. one investigator timed out).

**What comes out**  
Recovery log entries for operators—no automatic trade change.

**Example**  
Market investigator timed out; synthesis continued with three reports → logged so you see partial evidence in Recovery pane.

---

## Short recap (all eleven)

1. **Anomaly Detector** — in: watchlist and market data. Out: anomaly with severity.  
2. **Orchestrator Brief** — in: anomaly, baseline, **past** lessons (read only). Out: bullet brief for 3–6.  
3. **Market Investigator** — in: anomaly and brief. Out: technical findings.  
4. **Sentiment Investigator** — in: anomaly and brief. Out: news findings.  
5. **Risk Investigator** — in: anomaly, brief, policies. Out: position and limit findings.  
6. **Document Investigator** — in: anomaly and brief. Out: filing findings.  
7. **Orchestrator Synthesis** — in: four reports and policies. Out: action plan.  
8. **Decision Agent** — in: four reports and brief. Out: saved plan and approval flag.  
9. **Action Executor** — in: approved plan. Out: receipts.  
10. **Reflection Agent** — in: plan and actions (step 9). Out: lessons for **next** cycle.  
11. **Recovery Controller** — in: errors. Out: recovery log.

---

## Build guide (platform-neutral)

This spec does not prescribe a language, framework, or vendor. To build the app on any stack, an implementation must provide the following modules. Names below are conceptual—use whatever module / package conventions your platform uses.

### 1. Configuration module

Loads policies (limits, watchlist, quiet hours, contradiction policy), LLM credentials, parallelism and timeout settings, and external channel credentials. Exposes them as a single read-only object to the rest of the app.

### 2. Memory store

Durable storage for these collections (table, document store, or equivalent):

- Anomalies, plans, actions, pending approvals, memory (lessons + baselines), audit log, trace events.

Provides a small access layer for reading and writing each. The audit log must be append-only.

### 3. Data adapters

One adapter per external source, each with a defined interface so it can be swapped:

- Market data adapter (prices, volume, market volatility index, P/E).
- Headlines adapter.
- Regulatory filings adapter (with hardened XML parser).
- Simulated broker adapter (current position and paper trades).
- External channel adapters (alerts, journal, issue tracker), each with a mock fallback when credentials are missing.

### 4. LLM gateway

A single facade that:

- Routes prompts to the configured LLM provider.
- Supports tool / function calling and a small reasoning loop (sometimes called a ReAct loop).
- Caps the loop at a configurable maximum number of tool rounds.
- Returns a clear failure when the model declines to call the terminal tool.

### 5. Tool registry

A central place that defines:

- The schema of each tool (inputs, outputs).
- The handler that executes the tool against data adapters or the memory store.
- The set of tools each agent is allowed to call.

The conceptual tools are the ones listed earlier in this spec (Get baseline, Get recent lessons, Get price bars, Get peer returns, Get news headlines, Get position and risk, Get recent filings, Submit findings, Submit action plan).

### 6. Prompts module

A single place that holds every agent’s system prompt and goal-message builder. Editing the behavior of one agent must require editing only that agent’s block. Tool names in prompts must match the tool registry exactly.

### 7. Agents

Eleven agents implementing the roles described in sections 1–11. AI-backed agents (2–7) read prompts from the prompts module and call tools through the LLM gateway. Non-AI agents (1, 9, 10 partially, 11) implement their logic directly.

### 8. Orchestrator

Drives the ten-step cycle. Responsibilities:

- Run the cycle on a configurable interval.
- Run step 4 investigators in parallel with the configured timeout.
- Replace any failed investigator with a low-confidence stub.
- Call Decision Agent once per anomaly; let it call Synthesis under the hood.
- Apply the approval gate; either route plans straight to executor or write a pending-approval entry.
- Run reflection at the end of every cycle (per ticker, then once per session).
- Collect errors throughout and call Recovery Controller only if any were collected.
- Emit events on the live event stream at every meaningful step.

### 9. Operator UI

A read-mostly UI with three core panes:

- **Live Feed** — events as they happen.
- **Action Queue** — pending approvals with Approve / Reject buttons.
- **Recovery Log** — failures from the latest cycles.

The UI must function even if the LLM is offline (cycle still runs in rule mode).

### 10. Mock harness

A way to:

- Switch the orchestrator into mock mode at runtime.
- Trigger a single mock cycle from the UI.
- Load a fixture file containing pre-built anomaly records to inject.

### Editing guidelines

- **Adding a tool:** declare it in the tool registry with schema and handler, add the tool name to the relevant agent’s allowed-tools set, and reference the tool name in the agent’s prompt.
- **Tuning a prompt:** edit only that agent’s block in the prompts module. Do not move logic into prompts that belongs in code.
- **Changing a policy threshold:** update configuration. Do not hard-code thresholds in agents.
- **Adding a new agent:** create the agent role, add its prompt and goal builder, register its tools, and wire it into the orchestrator at the right step.
- **Schema changes:** version the memory store schema; never drop the memory or audit log collections without a backup.

### Default fallback prompt

For ad-hoc, non-agent LLM calls (e.g. quick text generation that isn’t one of the eleven roles), use this generic system prompt:

```
You are an assistant for Portfolio Guardian, a portfolio monitoring system.

Be concise and precise. Use numbers when available. Never invent financial data.
When asked for structured output, return valid JSON only with no markdown fences.
```

### Test plan (any platform)

- Unit tests: tool registry, reasoning loop, agentic-mode flag, decision aggregation, and rule-based fallbacks for every AI agent.
- Integration tests: at least one full cycle on the mock harness, asserting plans, receipts, and lessons are written.
- Failure-mode tests: disable LLM access, drop one external channel credential, force one investigator to raise, and confirm the cycle still finishes with a Recovery Log entry.
