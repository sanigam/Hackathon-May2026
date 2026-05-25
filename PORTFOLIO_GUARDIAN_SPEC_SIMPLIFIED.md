# Portfolio Guardian — Plain-English Functional Spec

> **What it is in one sentence:** An AI system that watches your stock watchlist around the clock, spots unusual events, figures out why they happened, and takes action — all while showing you its reasoning and asking for your approval when needed.

> **Built for:** *Building Agents for Real-World Challenges* hackathon  
> **Tech:** Gemini, Google Cloud Agent Builder, Arize ML observability, free data sources

---

## Table of Contents

1. [The Problem](#1-the-problem)
2. [What Portfolio Guardian Does](#2-what-portfolio-guardian-does)
3. [Who It's For](#3-who-its-for)
4. [What Makes This Different](#4-what-makes-this-different)
5. [How It Works — The Big Picture](#5-how-it-works--the-big-picture)
   - [Agentic Flow Diagram](#agentic-flow-diagram)
6. [What It Watches For](#6-what-it-watches-for)
7. [The AI Team (Agents)](#7-the-ai-team-agents)
   - [How Agents Hand Off to Each Other](#how-agents-hand-off-to-each-other)
   - [System Architecture Diagram](#system-architecture-diagram)
8. [What Actions It Can Take](#8-what-actions-it-can-take)
   - [What is MCP?](#what-is-mcp)
9. [How It Handles Failures](#9-how-it-handles-failures)
10. [What You See on Screen](#10-what-you-see-on-screen)
11. [The Demo Walkthrough](#11-the-demo-walkthrough)
12. [Tech Stack](#12-tech-stack)
    - [About the Financial Data Sources](#about-the-financial-data-sources)
13. [Setup Guide](#13-setup-guide)
14. [Configuration Cheat Sheet](#14-configuration-cheat-sheet)
15. [Project File Structure](#15-project-file-structure)
16. [Database Tables](#16-database-tables)
17. [What It Won't Do](#17-what-it-wont-do)
18. [Risks and How We Handle Them](#18-risks-and-how-we-handle-them)
19. [What Success Looks Like](#19-what-success-looks-like)
20. [Future Ideas](#20-future-ideas)
21. [Glossary of Key Terms](#21-glossary-of-key-terms)

---

## 1. The Problem

Individual investors can't watch their portfolios all day. When a stock makes a big move, breaking news drops, or a company files an SEC report, most people find out hours later — after the moment has passed.

Today's tools fall into two camps, and neither is good enough:

- **Dumb alerts** — they tell you *something* happened but not what to do about it
- **Chatbots** — they'll answer questions but only if you remember to ask

**Neither one actually acts.**

Portfolio Guardian fills that gap. It watches, thinks, proposes a response, asks for your OK, then carries it out — and remembers what it learned for next time.

---

## 2. What Portfolio Guardian Does

Think of it as a **junior analyst that never sleeps**. You give it a list of stocks to watch. It:

1. **Monitors** prices, news, and SEC filings every minute
2. **Detects** something unusual (a big price move, a surprising headline, a new filing)
3. **Investigates** — pulls in more data to understand *why* it happened
4. **Thinks out loud** — you can watch its reasoning in real time
5. **Proposes an action** — like writing a journal entry, sending a Slack alert, or trimming a position in a paper portfolio
6. **Asks for your approval** before doing anything significant
7. **Executes** the approved action and confirms it worked
8. **Recovers gracefully** if any tool or data source breaks down
9. **Learns** — records a short lesson so it handles similar events better next time

---

## 3. Who It's For

| Person | What they want |
|---|---|
| **Retail investor** | "Watch my 10 stocks overnight. Only wake me when something material happens — and tell me what to do." |
| **Hobbyist analyst** | "When NVDA jumps more than 5% before market open, pull the news and file a note in my Notion journal automatically." |
| **Risk-conscious user** | "If my portfolio's risk level gets too high, suggest a hedge and open a GitHub issue for me to review." |
| **Hackathon audience** | "Show me the agent's thoughts, let me approve actions, and prove it keeps running when an API breaks." |

---

## 4. What Makes This Different

Most hackathon projects build a chatbot that answers financial questions when you ask. Portfolio Guardian goes further on every dimension.

| What most tools do | What Portfolio Guardian does |
|---|---|
| Send a push notification | Detect the anomaly, investigate the cause, propose a specific action |
| Wait for a question | Run autonomously every minute without any user prompt |
| Show one data point | Synthesise price, volume, news, risk, and filings simultaneously |
| Give up when an API fails | Fail over to a backup automatically and keep running |
| Black-box decision | Stream every thought, tool call, and observation to the screen in real time |
| Log actions somewhere | Produce a full audit trail linking every action to the exact signal that triggered it |
| Learn nothing | Write a lesson after each cycle and update its own detection baselines |

**The loop that no retail tool closes today:**

```
DETECT → INVESTIGATE → DECIDE → APPROVE → EXECUTE → VERIFY → LEARN → repeat
```

Hedge funds and institutional desks have teams of analysts doing exactly this. Portfolio Guardian makes the same coverage available to any individual investor — autonomously, around the clock, on free data.

**Why this scores well at the hackathon specifically:**

| Hackathon criterion | How it is met |
|---|---|
| Live anomaly (unprompted) | Mock Stream injects a real recorded event; detector fires without user input |
| Agent thinking (visible) | Every internal step streams to the Reasoning Trace pane in real time |
| Action execution (real) | Notion page, Slack message, and GitHub issue are actually created with receipts |
| Recovery (demonstrated live) | Three failure drills built into the demo script — each recovered without operator help |
| Partner power via MCP | Arize MCP used for ML governance, not just data storage — shows mature agent design |
| Non-functional excellence | Async parallel agents, circuit breakers, JSON schema validation, write-only audit log |
| Innovation | Closes the full detect→decide→do→verify→learn loop — no current retail product does this |

---

## 5. How It Works — The Big Picture

Every minute, the system runs through a 10-step cycle:

```
Step 1 — OBSERVE      Look at all your stocks across every data channel
Step 2 — FILTER       Ignore events that were already handled this session
Step 3 — TRIAGE       Rank what matters: Info / Watch / Act
Step 4 — INVESTIGATE  Fan out to specialist agents (runs in parallel, up to 4 at once)
Step 5 — PLAN         Draft an action with a confidence score and estimated impact
Step 6 — APPROVE      Auto-run if confidence is high and impact is small; otherwise, ask you
Step 7 — EXECUTE      Carry out the approved action via connected tools
Step 8 — VERIFY       Confirm the action actually worked (read-back check)
Step 9 — REFLECT      Write a one-line lesson to memory; update baselines
Step 10 — RECOVER     If anything broke in steps 1–9, handle it without crashing
```

**Important:** The system runs this loop continuously in the background. You don't have to type a prompt — it fires on its own every tick.

### First Launch — How Baselines Are Set

On the very first run, there's no history to compare against. The system solves this by pulling 30 days of historical data for each ticker immediately on startup, computing initial statistical baselines (average return, average volume, etc.), and saving them to the local database. From that point on, every new signal is compared against those baselines, and they're updated after each cycle using the reflection step.

### Duplicate Anomaly Handling

If the same ticker triggers an anomaly twice within the same session window (e.g., NVDA appears again 2 minutes after already being investigated), the **Filter step** checks the database for a recent open anomaly on that ticker. If one exists and is still being handled, the duplicate is suppressed. This prevents the system from spinning up two parallel investigations for the same event.

### Agentic Flow Diagram

The diagram below shows exactly how the system moves through each cycle — including where it makes decisions, when it asks for your approval, and how recovery kicks in.

```mermaid
flowchart TD
    START([⏱ Scheduler Tick\nevery 60 seconds])
    START --> OBS

    OBS["Step 1 — OBSERVE\nPoll all 7 signal types\nfor every ticker in the watchlist"]
    OBS --> FLT

    FLT{"Step 2 — FILTER\nIs there already an open\nanomaly for this ticker?"}
    FLT -- Yes --> SKIP([Skip duplicate\nWait for next tick])
    FLT -- No --> TRI

    TRI{"Step 3 — TRIAGE\nHow serious is this signal?"}
    TRI -- Info only --> LOG([Log to Live Feed\nNo further action])
    TRI -- Watch or Act --> INV

    INV["Step 4 — INVESTIGATE\nFan out to 4 specialist agents in parallel\n(max 4 concurrent)"]
    INV --> A1["Market Investigator\nPrice · Volume · Peers"]
    INV --> A2["Sentiment Investigator\nNews headlines · Tone score"]
    INV --> A3["Risk Investigator\nPosition size · VaR · Limits"]
    INV --> A4["Document Investigator\nLatest SEC filings"]

    A1 --> PLN
    A2 --> PLN
    A3 --> PLN
    A4 --> PLN

    PLN["Step 5 — PLAN\nDecision Agent synthesises all findings\nOutputs: action steps + confidence score + dollar impact"]
    PLN --> APR

    APR{"Step 6 — APPROVE\nconfidence ≥ 0.85\nAND impact ≤ $250?"}
    APR -- Both true --> AUTO["Auto-Execute"]
    APR -- Either fails --> HUM["Human Approval Queue\nApprove · Reject · Edit"]
    HUM -- Rejected --> REJ([Log decision\nEnd this cycle])
    HUM -- Approved --> AUTO

    AUTO --> EXE["Step 7 — EXECUTE\nAction Executor calls MCP tools\nNotion · Slack · GitHub · Paper Broker"]
    EXE --> VER{"Step 8 — VERIFY\nRead-back check:\ndid the action actually work?"}

    VER -- Success --> REF["Step 9 — REFLECT\nWrite one-line lesson to memory\nRecompute detection baselines"]
    VER -- Failure --> REC["Step 10 — RECOVER\nRetry with back-off → switch fallback\n→ escalate if max retries exceeded"]
    REC -- Retry available --> EXE
    REC -- Max retries hit --> ESC([Escalate to Approval Queue\nLog failure in Recovery Log])

    REF --> DONE([Cycle complete ✓\nReceipt written to audit log\nWait for next tick])

    style START fill:#f7931e,color:#fff,stroke:none
    style DONE fill:#27ae60,color:#fff,stroke:none
    style SKIP fill:#bdc3c7,color:#555,stroke:none
    style LOG fill:#bdc3c7,color:#555,stroke:none
    style REJ fill:#bdc3c7,color:#555,stroke:none
    style ESC fill:#e74c3c,color:#fff,stroke:none
    style REC fill:#e74c3c,color:#fff,stroke:none
    style AUTO fill:#2980b9,color:#fff,stroke:none
    style HUM fill:#8e44ad,color:#fff,stroke:none
    style APR fill:#f39c12,color:#fff,stroke:none
```

---

## 6. What It Watches For

The system monitors **seven types of signals** across every stock in your watchlist:

| Signal | What it means | How it's detected |
|---|---|---|
| **Price spike** | The stock moved sharply in one minute | Return exceeds 3× its normal daily volatility |
| **Volume surge** | Unusually high trading activity | 5-minute volume is 3× the 20-day average |
| **Pre-market gap** | Big move before the market opened | Today's open is more than 2% away from yesterday's close |
| **News shock** | A surprising headline appeared | New article detected AND sentiment shifted more than 0.3 points from the 24-hour average |
| **SEC filing** | Company filed a report (e.g., 8-K, earnings) | New filing detected in EDGAR within the last 5 minutes |
| **Macro shock** | Market-wide fear spike | VIX above 25, or VIX jumped 20%+ in one day |
| **Fundamental drift** | Company's financial metrics shifted significantly | Latest reported figure is 10%+ away from the prior trend |

All thresholds are adjustable in the Settings panel — you don't need to edit code.

### When the Market Is Closed

If you run a demo outside market hours (or have no internet), a **Mock Stream** mode replays a pre-recorded sequence of events (e.g., a saved NVDA spike + news headline). The mock data was captured from a real market session and saved as a JSON file in the repo. The rest of the system runs identically — only the data source label changes from `LIVE` to `MOCK` in the UI.

---

## 7. The AI Team (Agents)

Portfolio Guardian uses a team of specialized AI agents, each with a focused job. They are coordinated by a central orchestrator.

| Agent | Plain-English Role |
|---|---|
| **Guardian Orchestrator** | The manager. Runs the 10-step loop, assigns work to specialists, and aggregates their findings. Powered by Google Cloud Agent Builder + Gemini. |
| **Anomaly Detector** | The watchman. Scans all data feeds every minute and raises an alert when something unusual happens. |
| **Market Investigator** | The quant. Pulls price history, trading volume, and peer comparisons when an alert fires. |
| **Sentiment Investigator** | The news reader. Fetches recent headlines and scores whether the tone is bullish, bearish, or neutral. |
| **Risk Investigator** | The risk manager. Checks how much of your portfolio is in the affected stock and whether any limits are being breached. |
| **Document Investigator** | The analyst. Reads the latest SEC filings for the affected company to see if the move is explained by a formal disclosure. |
| **Decision Agent** | The planner. Takes all the above findings and drafts a specific action plan with a confidence score (0–1) and estimated dollar impact. |
| **Action Executor** | The doer. Carries out the approved plan by calling external tools (Notion, Slack, GitHub, paper broker). |
| **Recovery Controller** | The safety net. Catches any failure anywhere in the loop and decides whether to retry, switch to a backup, or escalate to you. |
| **Reflection Agent** | The learner. After each completed cycle, writes a short lesson (e.g., "NVDA news spikes typically resolve within 30 minutes") and updates the detection baselines so future cycles are more accurate. |
| **Arize Observer** | The quality monitor. Logs signal quality, model performance, and detection accuracy to the Arize observability platform so you can spot if the system starts making worse decisions over time. |

### How Agents Hand Off to Each Other

Each specialist agent returns a structured result that the Decision Agent receives and synthesises. Here is exactly what gets passed at each handoff:

| Agent | What it returns to the Decision Agent |
|---|---|
| **Market Investigator** | Ticker, price change %, volume ratio vs average, peer comparison, nearest support/resistance levels |
| **Sentiment Investigator** | Number of recent headlines, average sentiment score (−1 to +1), delta from 24-hour baseline, top headline text |
| **Risk Investigator** | Current position size as % of portfolio, 1-day VaR estimate, whether any policy limit is breached, which limit and by how much |
| **Document Investigator** | Whether a new filing was found, filing type (8-K / 10-Q / etc.), one-sentence summary, whether any financial metric drifted >10% from trend |
| **Decision Agent → Orchestrator** | ActionPlan: list of steps, confidence score (0–1), estimated dollar impact, plain-English rationale, list of any contradictions found |
| **Action Executor → Audit Log** | Receipt per action: action ID, which MCP server was called, which tool, success/failure status, URL of created resource, timestamp |
| **Reflection Agent → Memory** | Lesson text, ticker it applies to, event type, updated baseline values for next cycle |

**What happens if an investigator is slow or fails?** The orchestrator sets a timeout for each investigator call (default: 10 seconds). If one times out, it passes the other three results to the Decision Agent with a `data_missing: true` flag on the slow agent. The Decision Agent factors this in — a missing risk assessment, for example, will lower the confidence score and likely trigger the human approval gate rather than auto-executing.

**What happens when investigators contradict each other?** The Decision Agent compares signals. If sentiment is strongly bullish (+0.7) but price is falling (−3%) with no filing found, it marks the situation as `contradictory` and adds both views to the ActionPlan. If `escalate_on_contradiction: true` is set in policies, this automatically goes to the human approval queue regardless of confidence score.

### System Architecture Diagram

This diagram shows how all the components connect — from the UI you see, through the AI agents, down to the data sources and external tools.

```mermaid
graph TB
    subgraph UI["🖥️  Streamlit UI — updates every second"]
        direction LR
        P1["Live Feed\n(signals + price chart)"]
        P2["Reasoning Trace\n(agent thoughts live)"]
        P3["Action Queue\n(Approve / Reject)"]
        P4["Recovery Log\n(failures + fallbacks)"]
        P5["Settings Panel\n(adjust thresholds live)"]
    end

    subgraph CLOUD["☁️  Google Cloud — Agent Builder + Gemini 1.5 Flash"]
        ORC["Guardian Orchestrator\nRuns the 10-step loop\nroutes work to agents"]
        DET["Anomaly Detector\nPolls every 60 s\n7 signal types"]
        DEC["Decision Agent\nSynthesises findings\ndrafts ActionPlan"]
        REFL["Reflection Agent\nWrites lessons\nupdates baselines"]
        RCV["Recovery Controller\nRetry · Fallback\nCircuit breaker · Escalate"]
    end

    subgraph SPEC["🤖  Specialist Agents (parallel, max 4 at once)"]
        direction LR
        AG1["Market\nInvestigator"]
        AG2["Sentiment\nInvestigator"]
        AG3["Risk\nInvestigator"]
        AG4["Document\nInvestigator"]
    end

    subgraph DATA["📡  Free Data Sources — no paid APIs"]
        direction LR
        D1["yfinance\n1-min bars\n(primary)"]
        D2["Stooq\ndaily data\n(fallback)"]
        D3["SEC EDGAR\nfilings\n(no key)"]
        D4["FRED\nVIX · rates\n(free key)"]
        D5["Yahoo / Google\nNews RSS\n(no key)"]
    end

    subgraph MCP["🔌  MCP Action Servers"]
        direction LR
        M1["Notion MCP\nTrading journal"]
        M2["Slack MCP\n#portfolio-alerts"]
        M3["GitHub MCP\nReview issues"]
        M4["Paper Broker\nSimulated trades\n(local FastAPI)"]
    end

    subgraph OBS["📊  Arize MCP — Partner Observability"]
        direction LR
        AR1["Signal quality\n& drift detection"]
        AR2["LLM call tracing\n(Phoenix)"]
        AR3["Fairness metrics\nper ticker"]
    end

    DB[("💾  SQLite\nsignals · anomalies · plans\nactions · memory · audit_log\nrecovery · trace_events")]

    LLM["🧠  LLM Layer\nGemini 1.5 Flash (primary)\nHugging Face (fallback)"]

    UI <-->|"1-second auto-refresh"| ORC
    ORC --> DET
    ORC --> SPEC
    ORC --> DEC
    ORC --> REFL
    ORC --> RCV
    DET -->|"polls"| DATA
    SPEC -->|"fetches"| DATA
    ORC -->|"MCP calls\n+ receipts"| MCP
    ORC -->|"logs metrics"| OBS
    ORC <-->|"read / write"| DB
    ORC -->|"reasoning\n& planning"| LLM
    RCV -->|"fallback chain"| DATA
    RCV -->|"alternate channel"| MCP
```

**Key design principle:** Every layer has a fallback. If yfinance fails, Stooq takes over. If Notion fails, GitHub + Slack take over. If Gemini fails, Hugging Face takes over. The system never has a single point of failure.

---

## 8. What Actions It Can Take

### What is MCP?

**MCP** stands for **Model Context Protocol** — an open standard created by Anthropic that defines how AI agents connect to external tools and services. Think of it like a universal plug adapter for AI: instead of needing custom code to talk to Notion, Slack, and GitHub separately, MCP provides one standard interface that works with all of them.

In Portfolio Guardian, MCP is used in two distinct ways:

**Action MCPs** — Notion, Slack, and GitHub each run an MCP server. When the agent wants to create a journal entry, it sends a standard MCP call to the Notion server, which then creates the page in your Notion workspace. The agent never needs to know the internals of Notion's own API. This also means that if Notion's API changes tomorrow, only the Notion MCP server needs updating — the agent code stays the same.

**Observability MCP** — Arize exposes an MCP server that accepts signal quality data, model performance metrics, and LLM traces. The agent logs to Arize through the exact same protocol as it logs to Notion — one consistent interface for everything.

This is why the hackathon specifically evaluates "Partner Power via MCP." MCP is what makes it possible for a single agent to talk to many different real-world services cleanly, and why actions in this system produce real, verifiable results rather than just text responses.

Every MCP call is validated against a JSON schema before it is dispatched, so a hallucinated or malformed argument from the agent is caught before it reaches any external service.

Every action is validated before it runs and produces a **receipt** (an ID, URL, and timestamp) that's saved to the audit log. You can always trace any action back to the exact signal that triggered it.

| Action | Where it goes | What it creates |
|---|---|---|
| **Journal entry** | Notion | A new page in your Trading Journal database |
| **Alert message** | Slack | A message in `#portfolio-alerts` |
| **Review issue** | GitHub | A tagged issue in your review repository |
| **Paper trade** | Local simulator | Updates a simulated portfolio (no real money ever moves) |
| **Follow-up check** | Scheduler | Queues a re-check in N minutes |
| **Quality log** | Arize | Records signal and model metrics for drift monitoring |

### Auto-Execute vs. Needs Your Approval

The system decides whether to run an action automatically or ask you first based on two conditions — **both** must be true for auto-execute:

- Confidence score ≥ 0.85 (the agent is very sure)
- Estimated dollar impact ≤ $250 (the stakes are low)

If either condition fails, the action sits in the **Approval Queue** until you click Approve or Reject.

### After Every Action — Verification

Before marking an action complete, the agent performs a read-back: for example, after creating a Notion page, it fetches the returned page ID and confirms the page exists. If verification fails, it either attempts a rollback or escalates to the Recovery Controller.

---

## 9. How It Handles Failures

The system is designed to keep running even when external services break. All failures are logged in the Recovery Log pane in plain English.

| What breaks | What happens |
|---|---|
| **Data API is slow (429/5xx error)** | Waits and retries with increasing delays (2s → 4s → 8s). After 3 failures, opens a circuit breaker and switches to the backup source (yfinance → Stooq). |
| **Data source completely down** | Circuit breaker stays open for 5 minutes. Backup source takes over automatically. Loop continues without interruption. |
| **AI model quota exhausted** | Switches from Gemini to a free Hugging Face model for sentiment and classification tasks. Reasoning-heavy tasks queue until Gemini recovers. |
| **Two signals contradict each other** | e.g., news is very positive (+0.7) but price is falling (-3%). The agent flags this as `needs_human` and puts both views in the Approval Queue for you to decide. |
| **Tool returns garbled output** | JSON schema validation catches it. The agent re-prompts itself up to 2 times with a corrective instruction. If it still fails, it escalates. |
| **An action tool fails** | e.g., Notion token expired → automatically falls back to creating a GitHub issue and posting a Slack message instead. |
| **Agent gets stuck in a loop** | Hard limit of 8 reasoning steps per cycle. If hit, the agent summarizes what it found so far and escalates to the Approval Queue. |
| **Detection baselines go stale** | The nightly Reflection job rewrites memory from recent outcomes. You can also trigger this manually with the "Force Reflect" button. |

---

## 10. What You See on Screen

The Streamlit UI has four live panes that update every second, plus a Settings panel.

### Pane 1 — Live Feed
A running list of every signal and anomaly, color-coded by severity. Includes a Plotly chart showing the stock's price over time with markers where anomalies were detected and actions were taken.

### Pane 2 — Reasoning Trace *(the main demo moment)*
Watch the agent think in real time. Every thought, tool call, and observation appears as it happens:

```
[10:31:02] 🧠 Guardian    — NVDA spiked +4.2%, volume 5×. Likely news-driven.
[10:31:03] 🔧 Sentiment   — fetch_news(NVDA, window=15m)
[10:31:05] 👁  Sentiment   — 3 headlines found, average sentiment +0.62
[10:31:06] 🧠 Guardian    — Bullish catalyst confirmed. Checking position size.
[10:31:07] 🔧 Risk        — position_size(NVDA)
[10:31:08] 👁  Risk        — 14% of portfolio (policy limit: 10%)
[10:31:09] ✅ Decision    — Trim 4% to stay within policy. Confidence: 0.81.
```

### Pane 3 — Action Queue
Lists pending action plans with **Approve / Reject / Edit** buttons. Shows the expected portfolio change so you know exactly what you're approving before you click.

### Pane 4 — Recovery Log
A plain-English narrative of every retry, fallback, and escalation:

```
[10:34:11] ⚠️  yfinance returned 429 → waiting 2s (attempt 1/3)
[10:34:13] ⚠️  yfinance still failing → waiting 4s (attempt 2/3)
[10:34:17] 🔁  Circuit breaker OPEN for yfinance (5 min) → switching to Stooq
[10:34:18] ✅  Stooq OK — loop continues normally
```

### Settings Panel
Lets you adjust detection thresholds and approval rules live during the demo — no code edits required. Changes take effect on the next tick.

---

## 11. The Demo Walkthrough

The demo runs for about 8 minutes and hits all four required hackathon moments. The Mock Stream is used to guarantee reproducibility even if the market is closed.

| Time | What's happening | What the audience sees |
|---|---|---|
| **0:00** | App opens; watchlist preloaded (NVDA, AAPL, MSFT, TSLA, AMD) | Four panes go live; the detector starts ticking |
| **0:30** | Mock Stream injects a +5% NVDA spike with a fresh news headline | 🔴 Red badge appears in Live Feed — no one typed anything |
| **1:00** | Agents begin investigating | Reasoning Trace streams thoughts → tool calls → conclusions in real time |
| **2:30** | Agent proposes: "Trim 4%, write journal entry, post Slack alert." Presenter clicks Approve. | Notion page appears, Slack message posts, paper portfolio updates — all with receipts |
| **4:00** | Presenter blocks the yfinance data source | Recovery Log narrates back-off → circuit break → Stooq fallback; loop keeps going |
| **5:00** | Presenter revokes the Notion token | Action Executor falls back to GitHub issue + Slack; user is notified in the Recovery Log |
| **6:00** | Presenter invalidates the Gemini API key | System switches to Hugging Face for sentiment; trace continues uninterrupted |
| **7:00** | Reflection Agent runs | Memory pane updates with: "NVDA news-driven spikes typically resolve within 30 minutes" |
| **7:30** | Presenter opens audit log | Clicking any action shows the full chain: signal → investigation → plan → approval → execution → receipt |

---

## 12. Tech Stack

Everything used is **free tier** — no paid APIs, no paid data feeds.

| What it does | Tool |
|---|---|
| **Primary AI brain** | Gemini 1.5 Flash (free tier) |
| **AI fallback** | Hugging Face Inference API — `cardiffnlp/twitter-roberta-base-sentiment` |
| **Agent orchestration** | Google Cloud Agent Builder |
| **ML observability (partner)** | Arize MCP — signal quality, drift, fairness metrics, LLM tracing |
| **UI** | Streamlit with live-streaming panes |
| **Scheduling** | APScheduler + Python asyncio |
| **Local storage** | SQLite (memory, audit log, trace events) |
| **Price data (primary)** | yfinance |
| **Price data (backup)** | Stooq (no API key required) |
| **SEC filings** | EDGAR public API (no key required) |
| **Macro data** | FRED (free API key) |
| **News** | Yahoo / Google News RSS feeds (no key required) |
| **Charts** | Plotly |
| **Optional cloud deploy** | Cloud Run (free tier) |

### Why Arize?

Arize is the partner MCP integration. It solves a real problem for autonomous agents: without observability, you can't tell if the anomaly detector is getting worse over time. Arize tracks signal quality, flags when detection accuracy drifts, measures false positive/negative rates per ticker, and provides a visual trace of every LLM call. The free tier covers everything needed for this demo.

### About the Financial Data Sources

All data sources are **100% free**. Here is what each one provides, how it is used, and what its limitations are.

---

**yfinance** — *Primary price and volume data*

An open-source Python library that wraps Yahoo Finance's data feed. No API key or account required.

What it provides: historical price bars (open/high/low/close/volume) at 1-minute, 5-minute, and daily granularity; real-time quotes (15-minute delayed on the free tier); company fundamentals and dividend history.

How it is used here: 1-minute bars feed the price spike detector; 5-minute volume data feeds the volume surge detector.

Limitations to be aware of: This is an unofficial wrapper — Yahoo Finance can change their backend without notice and yfinance may temporarily break. Pre-market data from Yahoo is unreliable, which is why Stooq is used for pre-market gap detection instead. Aggressive polling (faster than 60 seconds) can trigger rate limiting.

---

**Stooq** — *Backup price data and pre-market gap detection*

A Polish financial data service available at stooq.com. No API key or account required. Highly reliable with generous rate limits.

What it provides: End-of-day historical data (daily open, high, low, close, volume) for stocks, indices, currencies, and commodities worldwide.

How it is used here: Two roles — (1) as the automatic fallback when yfinance is unavailable, and (2) as the primary source for pre-market gap detection, since comparing yesterday's close to today's open only needs daily data.

Important limitation: Stooq provides daily data only — no intraday (no 1-minute bars). This means it cannot replace yfinance for price spike or volume surge detection. It is a fallback for daily-granularity signals only.

---

**SEC EDGAR** — *Company filings*

The official US Securities and Exchange Commission public filing database. Free to use with no API key required. Rate limit: 10 requests per second (SEC's own guidance).

What it provides: Every public company filing — 10-K (annual report), 10-Q (quarterly report), 8-K (material event disclosure), and XBRL-tagged structured financial data from those filings.

How it is used here: The filing event detector polls the EDGAR submissions feed for new 8-K filings within the last 5 minutes. The Document Investigator reads XBRL data to detect fundamental drift (e.g., revenue down 12% vs prior quarter trend).

Why 8-K filings matter: Companies are legally required to file an 8-K within four business days of any "material event" — earnings results, mergers, executive changes, major lawsuits, or bankruptcy. An 8-K filing is one of the most reliable signals that something significant has happened.

---

**FRED (Federal Reserve Economic Data)** — *Macro indicators*

Operated by the Federal Reserve Bank of St. Louis. Free with a simple API key (instant sign-up at fred.stlouisfed.org — no credit card, no wait).

What it provides: Over 800,000 economic time series covering interest rates, inflation, employment, GDP, yield curves, housing, and market indicators.

Three series used in this system:
- **VIXCLS** — the CBOE Volatility Index daily closing value. VIX is the market's "fear gauge": above 25 signals elevated anxiety; a single-day jump of 20%+ is a macro shock. Note: FRED's VIX data is end-of-day only. For intraday VIX readings, the system uses yfinance with the `^VIX` ticker.
- **DFF** — the Federal Funds Effective Rate (the overnight lending rate set by the Fed). Sudden changes signal a shift in monetary policy that affects all stocks.
- **T10Y2Y** — the spread between 10-year and 2-year US Treasury yields. When this goes negative (inverted yield curve), it has historically preceded recessions by 6–18 months.

Limitation: Most FRED series are updated at end of day or weekly — not in real time.

---

**Yahoo Finance & Google News RSS feeds** — *News headlines*

Free RSS feeds that require no API key or account.
- Yahoo Finance: `https://feeds.finance.yahoo.com/rss/2.0/headline?s=NVDA`
- Google News: `https://news.google.com/rss/search?q=NVDA+stock`

What they provide: Recent news headlines, publication timestamps, and source names for any company or topic.

How they are used here: The Sentiment Investigator polls these feeds for each ticker when an alert fires. It detects two things — whether a new headline appeared at all (event detection) and whether the average sentiment of recent headlines shifted more than 0.3 points from the 24-hour baseline (news shock detection).

Limitation: RSS feeds provide headlines only, not full article text. Some stories appear with a short delay. Heavy polling can trigger rate limits — the 60-second tick interval and ETag caching keep usage well within safe bounds.

---

**Hugging Face Inference API** — *Fallback sentiment model*

Free tier of Hugging Face's hosted model inference service. A free account at huggingface.co provides a token, though many public models work without one.

Model used: `cardiffnlp/twitter-roberta-base-sentiment` — a sentiment classifier trained on approximately 58 million tweets. It returns three probability scores: Positive, Neutral, and Negative. The net sentiment score used in the system is: Positive − Negative, ranging from −1.0 (very negative) to +1.0 (very positive).

Note on model choice: This model was trained on tweets, not financial news. A more financially accurate alternative is `ProsusAI/finbert`, which was trained on financial text. The Twitter model is used because it is fast, lightweight, and sufficient for a hackathon demo. Swapping to FinBERT is a straightforward future improvement.

When it is used: Only as a fallback when the Gemini API quota is exhausted. Under normal operation, Gemini 1.5 Flash handles sentiment scoring.

Free tier limit: Approximately 30,000 inference calls per month before throttling.

---

## 13. Setup Guide

The entire application can be developed and tested locally on a Mac. Cloud deployment is optional and only needed for the live demo URL.

**Step 1 — Google Cloud project**
- Create or select a project
- Enable billing (required even to stay within free quotas)
- Enable these APIs: Vertex AI, Cloud Run, Cloud Build, Artifact Registry, Secret Manager, Cloud Logging

**Step 2 — Service account**
- Create `portfolio-guardian-sa`
- Grant roles: `aiplatform.user`, `run.invoker`, `logging.logWriter`, `secretmanager.secretAccessor`
- Download the JSON key for local testing (`GOOGLE_APPLICATION_CREDENTIALS`)

**Step 3 — Store secrets**
- Put Notion, Slack, GitHub tokens and the Arize API key in Secret Manager (not in code)

**Step 4 — Configure Agent Builder**
- Create the orchestrator agent: `guardian-orchestrator`
- Create specialist agents: market, sentiment, risk, document, decision, reflection
- Set Gemini 1.5 Flash as the default model
- Register tool schemas (validated input/output contracts) for each agent

**Step 5 — Register MCP tools**
- Action tools: `create_notion_entry`, `post_slack_alert`, `create_github_issue`, `paper_trade_execute`
- Arize tools: `log_signal_batch`, `log_prediction_drift`, `log_fairness_metrics`

**Step 6 — Run locally**
```bash
python core/orchestrator.py     # background agent loop
streamlit run app.py            # UI
```

**Step 7 — Pre-demo checks**
- [ ] Health check: yfinance, Stooq, SEC EDGAR, RSS feeds responding
- [ ] MCP connectivity: Notion, Slack, GitHub tokens valid
- [ ] Mock Stream dry run produces the expected NVDA spike
- [ ] Failure drills: block yfinance → Stooq takes over; revoke Notion → GitHub fallback; kill Gemini key → HF fallback
- [ ] Arize dashboard showing live metrics

**Demo-day tips:**
- Keep `TICK_SECONDS=60` to avoid hitting free-tier rate limits
- Limit the watchlist to 5–8 symbols for consistent latency
- Pre-warm Agent Builder sessions 5–10 minutes before the demo starts
- Pin one deterministic Mock Stream scenario so the live anomaly fires on cue

---

## 14. Configuration Cheat Sheet

**`.env` file**

```
GEMINI_API_KEY=...
FRED_API_KEY=...           # optional
HF_TOKEN=...               # optional fallback LLM
ARIZE_API_KEY=...          # partner observability
ARIZE_SPACE_KEY=...        # Arize workspace ID
TICK_SECONDS=60
MAX_PARALLEL_AGENTS=4
MAX_REACT_STEPS=8
NOTION_MCP_URL=...
SLACK_MCP_URL=...
GITHUB_MCP_URL=...
```

**`policies.yaml` file**

```yaml
position_limit_pct: 10              # no single stock should exceed 10% of portfolio
portfolio_var_limit_pct: 3          # 1-day 95% Value-at-Risk ceiling
auto_execute_max_impact_usd: 250    # actions above $250 estimated impact require your approval
auto_execute_min_confidence: 0.85   # actions below 85% confidence require your approval
escalate_on_contradiction: true     # always ask when signals conflict
quiet_hours: ["22:00", "07:00"]     # suppress escalations during these hours; actions queue instead
```

> **Note on quiet hours:** Between 10 pm and 7 am, the system still runs and detects anomalies, but it does *not* send alerts or ask for approval. Pending actions sit in the queue and are presented to you when quiet hours end.

---

## 15. Project File Structure

```
portfolio-guardian/
│
├── app.py                        ← Streamlit entry point (run this to start the UI)
├── requirements.txt
├── Dockerfile
├── policies.yaml                 ← Your rules (limits, thresholds, quiet hours)
├── .env.example
│
├── core/
│   ├── orchestrator.py           ← Main 10-step loop
│   ├── event_bus.py              ← Publishes events to the UI
│   ├── memory.py                 ← Lessons + baselines stored in SQLite
│   └── audit.py                  ← Write-only audit trail
│
├── agents/
│   ├── anomaly_detector.py
│   ├── market_investigator.py
│   ├── sentiment_investigator.py
│   ├── risk_investigator.py
│   ├── document_investigator.py
│   ├── decision_agent.py
│   └── reflection_agent.py
│
├── execution/
│   ├── action_executor.py
│   ├── mcp_clients/
│   │   ├── notion.py
│   │   ├── slack.py
│   │   └── github.py
│   └── paper_broker.py           ← Local simulated portfolio (FastAPI)
│
├── recovery/
│   ├── controller.py
│   ├── circuit_breaker.py
│   └── fallback_chain.py
│
├── providers/
│   ├── yfinance_provider.py      ← Primary price data
│   ├── stooq_provider.py         ← Backup price data (no API key needed)
│   ├── sec_edgar_provider.py
│   ├── fred_provider.py
│   └── rss_provider.py
│
├── llm/
│   ├── gemini_client.py
│   └── hf_client.py              ← Fallback model
│
├── ui/
│   ├── live_feed.py
│   ├── reasoning_trace.py
│   ├── action_queue.py
│   └── recovery_log.py
│
└── tests/
    ├── test_anomaly.py
    ├── test_recovery.py
    └── fixtures/mock_stream.json  ← Pre-recorded event sequence for demos
```

---

## 16. Database Tables

All data is stored locally in a SQLite file. Arize receives a copy of signal and model data for observability.

| Table | What it stores |
|---|---|
| `signals` | Every raw data point collected (price, volume, sentiment score, etc.) |
| `anomalies` | Events that crossed a threshold — open/closed status, severity |
| `plans` | Action plans generated by the Decision Agent — confidence, impact, steps |
| `actions` | Individual steps executed — which tool, what args, result, receipt |
| `memory` | Lessons written by the Reflection Agent, one per completed anomaly cycle |
| `audit_log` | Write-only record of everything that happened and who/what caused it |
| `recovery` | Every failure, what strategy was used, whether it worked |
| `trace_events` | Real-time stream of agent thoughts, tool calls, and decisions (feeds the UI) |

---

## 17. What It Won't Do

- **No real trades.** The paper broker is a local simulation. No brokerage integration, no real money.
- **No financial advice.** The UI footer shows a disclaimer. The system proposes actions based on rules you define; it is not a licensed advisor.
- **No paid data.** Every data source is free and public.
- **No multi-user support in v1.** Single local user only. No accounts, no permissions model.
- **No scraping.** Only official public APIs and RSS feeds.

---

## 18. Risks and How We Handle Them

| Risk | Mitigation |
|---|---|
| Free LLM quota runs out mid-demo | HF Inference fallback + pre-cached responses for known scenarios |
| RSS feed gets rate-limited | 60-second polling interval + ETag caching to avoid redundant requests |
| MCP server takes too long to start | Health check runs on app launch; status badges show readiness before demo begins |
| Too many false-positive anomalies | User-adjustable thresholds + minimum severity filter (ignore `info` level if desired) |
| Agent hallucinates bad tool arguments | JSON schema validation gates every MCP call before dispatch |
| Network is flaky at the demo venue | Mock Stream toggle bypasses all live network calls entirely |
| Market is closed during the demo | Same Mock Stream solution — clearly labeled in UI |
| Arize hits a rate limit | Signals are batched and uploaded hourly; demo mode can disable Arize logging entirely |
| Arize dashboard isn't ready on demo day | Pre-configure monitors offline; share a read-only dashboard URL as backup |

---

## 19. What Success Looks Like

The demo is considered a success if, in a single uninterrupted 8-minute run, the audience can point to all five of these:

1. ✅ A **live anomaly** appearing on screen without anyone typing a prompt
2. ✅ A **visible reasoning trace** showing exactly why the agent made the decision it made
3. ✅ At least **two real actions** executed via MCP-connected tools, each with a receipt
4. ✅ At least **two automatic recoveries** — one data source failover, one MCP failover — without operator help
5. ✅ A complete **audit trail** that traces every action back to the original signal that triggered it

### Submission Deliverables

| What | Format |
|---|---|
| Live application | Hosted URL (Cloud Run) |
| Source code | Public GitHub repo with LICENSE, Dockerfile, setup instructions |
| Demo video | ≤3-minute MP4 highlight reel of the 8-minute demo |
| Devpost entry | Team name, description, links to repo and video |

---

## 20. Future Ideas

These are out of scope for the hackathon but natural next steps:

- **Multi-user accounts** with per-user watchlists and policies
- **Real brokerage integration** — Alpaca paper trading first, then opt-in live trading
- **Smarter memory** — use Vertex AI Vector Search to recall patterns across tickers ("this is similar to the NVDA gap in March")
- **Self-tuning thresholds** — learn from your approve/reject history to adjust sensitivity automatically
- **Mobile push notifications** via a partner MCP
- **Deeper Arize integration** — custom fraud-detection models, explainability layers for each decision

---

## 21. RAG Chatbot Add-On — Powered by PageIndex

This section describes the **Document Research layer** that sits alongside Portfolio Guardian's autonomous monitoring loop. While the monitoring loop detects anomalies and acts, the RAG chatbot lets you ask deep questions about any company in your watchlist — grounded in real SEC filings and earnings transcripts, with citations.

---

### What Problem This Solves

Portfolio Guardian already detects *that* something unusual happened (price spike, news shock, SEC filing). What it cannot do is answer *qualitative* questions that require reading and reasoning over long documents:

- *"What did NVDA's CFO say about data centre margins in the last earnings call?"*
- *"What risk factors does TSLA's latest 10-K cite that could explain today's drop?"*
- *"Did AAPL's most recent 8-K disclose anything about the regulatory investigation?"*

These questions live inside dense, structured financial documents. A traditional keyword search gives you the wrong paragraph. A vector/embedding search gives you a semantically similar paragraph that may still be the wrong answer. PageIndex solves this differently.

---

### How PageIndex Works (Plain English)

PageIndex is a **vectorless, reasoning-based RAG** system — no embeddings, no vector database, no document chunking. Instead it works in two phases:

**Phase 1 — Build a Tree Index**
When a new document is ingested (e.g., NVDA's Q3 10-Q), PageIndex reads the document and builds a hierarchical tree — like an intelligent table of contents with a short summary at every level: document → part → section → subsection → paragraph. The full document structure is preserved; nothing is cut up into arbitrary chunks.

**Phase 2 — Reason Through the Tree**
When a question arrives, an LLM reasons its way down the tree — like a human analyst using an index. It reads the top-level summaries, decides which branch is most likely to contain the answer, navigates down to that section, reads it, and returns the answer with an exact document reference showing the reasoning path it took.

This is why it achieves **98.7% accuracy on FinanceBench** — a benchmark of questions over real SEC filings. Similarity-based retrieval can't match this on structured financial documents because *similarity ≠ relevance*. PageIndex finds the right section because it reasons about document structure, not because it matched keywords.

**Key properties:**
- No vector database — nothing to set up or maintain
- No chunking — full document structure is preserved
- Full explainability — every answer shows which path through the document was taken
- Open source (MIT licence), pip-installable
- Has a published MCP server (`pageindex-mcp`) — drops in alongside existing MCPs
- Free tier: 1,000 pages (enough for 5–8 tickers × multiple quarters)

---

### How It Integrates with Portfolio Guardian

PageIndex connects at two places in the existing system — one upgrade to an existing agent, and one new UI pane.

**Integration 1 — Upgraded Document Investigator**

The Document Investigator currently does a basic EDGAR check: "was there a new filing in the last 5 minutes?" With PageIndex, it becomes a full document analyst. When an anomaly fires, instead of just returning the filing type, it asks:

- *"Does this 8-K contain any disclosure that explains today's price move?"*
- *"How does this quarter's revenue compare to management's prior guidance?"*
- *"Are there any new risk factors in this filing that weren't in the previous one?"*

It receives a cited, section-level answer — which the Decision Agent can include in its rationale and the Reasoning Trace can display to the audience.

**Integration 2 — New Document Chat Pane**

A fifth pane added to the Streamlit UI. A simple chat interface where the user types any question about any ticker in their watchlist and gets a sourced answer backed by the indexed documents. Every answer shows the document name, section, and the reasoning path the LLM took to reach it.

Example exchange during the demo:

```
User:   What did NVDA's management say about GPU supply constraints
        in the last earnings call?

PageIndex: From NVDA Q3 2024 Earnings Transcript — Management Discussion,
        CFO Colette Kress stated: "We continue to see strong demand
        outpacing our supply capabilities, particularly in our data
        centre segment. We expect this to partially normalise by
        mid-2025 as our supply chain partnerships mature."
        [Path: Transcript → Management Discussion → Supply Chain Outlook]
```

---

### Updated Architecture

PageIndex slots into the existing system with minimal changes. Only two additions: a new ingestion trigger and the MCP connection.

```mermaid
graph TB
    subgraph NEW["📑 PageIndex Add-On"]
        PI["PageIndex\nTree Indexer"]
        PQ["PageIndex\nQuery Engine"]
        PIMC["pageindex-mcp\nMCP Server"]
    end

    subgraph DOCS["📂 Document Sources"]
        SEC["SEC EDGAR\n10-K · 10-Q · 8-K\n(auto-fetched on filing detected)"]
        TRANS["Earnings Transcripts\n(pre-downloaded text files\nfor demo tickers)"]
    end

    subgraph EXIST["Existing System"]
        DET["Filing Detector\n(already watching EDGAR)"]
        DINV["Document Investigator\n(upgraded to use PageIndex)"]
        ORC["Guardian Orchestrator"]
        UI["Streamlit UI"]
    end

    DET -->|"New filing detected"| PI
    TRANS --> PI
    SEC --> PI
    PI -->|"Tree index built"| PQ
    PQ <-->|"MCP calls"| PIMC
    DINV -->|"Query via MCP"| PIMC
    UI -->|"Document Chat pane\n(new Pane 5)"| PIMC
    ORC --> DINV

    style NEW fill:#e8f4fd,stroke:#2980b9
    style DOCS fill:#fef9e7,stroke:#f39c12
```

---

### Document Sources

**SEC Filings — Automatic**

The filing detector already watches EDGAR for new 8-K, 10-Q, and 10-K submissions. When one is detected, the same event that triggers the Document Investigator now also triggers PageIndex ingestion. The PDF is fetched from EDGAR, parsed, and a tree index is built automatically. No manual work required.

| Filing type | What it contains | How often |
|---|---|---|
| **10-K** | Full annual report — business overview, risk factors, full financials | Once per year |
| **10-Q** | Quarterly report — quarterly financials, management discussion | 3× per year |
| **8-K** | Material event disclosure — earnings, mergers, executive changes, legal | Within 4 business days of any major event |

**Earnings Transcripts — Semi-Automatic**

Transcripts are not on EDGAR. For the hackathon demo, the simplest approach is to pre-download the last four quarters of transcripts for each demo ticker (NVDA, AAPL, MSFT, TSLA, AMD) as plain text files. These are freely available from Motley Fool, Seeking Alpha, and company investor relations pages.

At startup, the system indexes all pre-loaded transcripts. New transcripts can be added manually after each earnings call. A post-hackathon improvement would be to scrape/parse them automatically.

**Storage**

PageIndex stores the tree index in a local cache directory (similar to SQLite — a folder of JSON tree files, one per document). No cloud database needed for the hackathon.

---

### MCP Setup

Since `pageindex-mcp` already exists as a published MCP server, integration follows the same pattern as Notion, Slack, and GitHub:

**Add to `.env`:**
```
PAGEINDEX_API_KEY=...        # free tier at dash.pageindex.ai
```

**Add to MCP server config:**
```json
{
  "mcpServers": {
    "pageindex": {
      "type": "http",
      "url": "https://api.pageindex.ai/mcp",
      "headers": {
        "Authorization": "Bearer your_pageindex_api_key"
      }
    }
  }
}
```

**Or run locally (open-source, no API key):**
```json
{
  "mcpServers": {
    "pageindex": {
      "command": "npx",
      "args": ["-y", "@pageindex/mcp"]
    }
  }
}
```

The local option uses the open-source PageIndex library directly — zero cost, no account needed, best for a hackathon where all free-tier limits need to be managed carefully.

**Tools exposed by pageindex-mcp:**

| Tool | What it does |
|---|---|
| `index_document` | Ingest a PDF or text file and build the tree index |
| `query_document` | Ask a natural language question; returns answer + reasoning path + source reference |
| `list_documents` | List all indexed documents |
| `delete_document` | Remove a document from the index |

---

### Tech Additions Required

| What | How | Cost |
|---|---|---|
| PageIndex library | `pip install pageindex` | Free (MIT licence) |
| pageindex-mcp server | `npx @pageindex/mcp` or cloud API | Free (1,000 pages on free tier; unlimited local) |
| PDF parsing | `pypdf` (already likely in requirements) | Free |
| Transcript text files | Pre-download for 5 demo tickers | Free (manual) |
| New Streamlit pane | `ui/document_chat.py` — ~50 lines | No external dependency |
| New agent trigger | In `anomaly_detector.py`: trigger ingestion on new filing | Minor code addition |

New file additions to the project structure:

```
├── agents/
│   └── document_investigator.py    ← upgraded to use PageIndex MCP
├── ui/
│   └── document_chat.py            ← new Document Chat pane
├── mcp_clients/
│   └── pageindex.py                ← new MCP client (same pattern as notion.py)
└── data/
    └── transcripts/
        ├── NVDA_Q3_2024.txt
        ├── NVDA_Q2_2024.txt
        ├── AAPL_Q3_2024.txt
        └── ...                     ← pre-loaded earnings transcripts
```

---

### What It Adds to the Demo

This becomes the **sixth demo moment** — unique to Portfolio Guardian, no other hackathon entry is likely to have it.

| Time | What happens | What the audience sees |
|---|---|---|
| **t ≈ 3:00** | After approving the NVDA action plan, presenter types in Document Chat | The chat pane lights up — a new UI interaction |
| **t ≈ 3:05** | Question: *"What did NVDA's management say about GPU supply in the last earnings call?"* | PageIndex navigates the transcript tree in real time |
| **t ≈ 3:08** | Answer appears with a direct management quote and section reference | Audience sees a cited, sourced answer — not a hallucination |
| **t ≈ 3:10** | Presenter asks a second question: *"What risk factors does NVDA's 10-K cite?"* | PageIndex navigates to the Risk Factors section and returns a structured list |

This moment demonstrates that Portfolio Guardian is not just a trading bot — it is a complete research platform.

---

### Accuracy and Limitations

**Why PageIndex outperforms traditional vector RAG on financial documents:**

Traditional vector RAG splits a 120-page 10-K into ~500-token chunks. The executive summary, the MD&A, and the footnotes all get similar embedding scores for "revenue growth" — so the retriever returns all three, and the LLM synthesises a confused or incomplete answer. PageIndex instead navigates: "Revenue growth question → MD&A section → Revenue subsection → Q3 paragraph." It retrieves one precise passage with full context.

**Limitations to be aware of:**

Building the tree index takes longer than simple chunking — roughly 30–60 seconds per 100-page document on first ingestion. This is a one-time cost per document; subsequent queries are fast. For a demo with pre-indexed documents loaded at startup, this delay is invisible.

Earnings transcripts must still be sourced manually for the hackathon. An automated transcript pipeline (fetching from IR pages or using a speech-to-text API on earnings call audio) is the natural post-hackathon improvement.

---

### Updated Success Criteria

Adding this module extends the success criteria from five to six points:

1. ✅ A live anomaly appearing without prompting
2. ✅ A visible reasoning trace explaining the agent's decision
3. ✅ At least two real actions via MCP-connected tools, with receipts
4. ✅ At least two automatic recoveries without operator help
5. ✅ A complete audit trail linking every action to its triggering signal
6. ✅ **At least one Document Chat answer with a cited source and reasoning path** — demonstrating that the system can reason over real financial documents, not just structured data

---

## 22. Glossary of Key Terms

A quick reference for anyone who encounters an unfamiliar term while reading this document.

| Term | Plain-English Meaning |
|---|---|
| **Agent** | An AI system that can take actions on its own — not just answer questions, but call APIs, make decisions, and execute tasks without being prompted each time. |
| **Anomaly** | Something statistically unusual — a price move, volume spike, or news event that deviates significantly from recent history. Not every anomaly requires action; the Triage step decides. |
| **APScheduler** | A Python library that runs tasks on a schedule. Used here to fire the 10-step cycle every 60 seconds in the background while the UI is running. |
| **Arize / Phoenix** | Arize is an ML observability platform that monitors AI model quality over time. Phoenix is its tool specifically for visualising every step inside an LLM call — like a flight recorder for AI reasoning. |
| **Baseline** | The historical average used as a reference point. If NVDA's average 1-minute return volatility is 1.5%, a 4.5% move is 3× the baseline — which triggers an alert. Baselines are updated after every cycle. |
| **Circuit breaker** | Borrowed from electrical engineering. When a data source fails repeatedly, the circuit breaker "trips" and stops retrying for 5 minutes, automatically switching to the backup. Prevents wasted retries from slowing the system down. |
| **Confidence score** | A 0–1 number the Decision Agent assigns to its own recommendation. 0.85 means 85% confident. Actions below this threshold require your approval rather than auto-executing. |
| **Drift** | When a model's behavior changes over time, often without anyone noticing. For example, if the anomaly detector starts producing too many false positives, Arize detects this drift and flags it. |
| **Fallback chain** | A priority-ordered list of alternatives. Example: yfinance → Stooq → cached data. The system tries each option in order until one succeeds. |
| **Gemini 1.5 Flash** | Google's fast, efficient AI language model used for reasoning, planning, and text analysis throughout the agent pipeline. The "Flash" variant is optimised for speed and available on a free tier. |
| **MCP (Model Context Protocol)** | An open standard (created by Anthropic) that defines how AI agents connect to external tools. Like a universal plug adapter — one standard interface works for Notion, Slack, GitHub, Arize, and any other MCP-compatible service. |
| **Orchestrator** | The "manager" agent that runs the overall 10-step loop and delegates specific tasks to specialist agents. Powered by Google Cloud Agent Builder and Gemini. |
| **Paper trading / Paper broker** | Simulated buying and selling with no real money. The paper broker tracks a fictional portfolio to demonstrate what trades the agent would recommend — useful for testing strategy without financial risk. |
| **ReAct loop** | A pattern for AI reasoning: **Re**ason → **Act** → Observe, then repeat. The agent thinks about what to do, does it, sees what happened, then thinks again. `MAX_REACT_STEPS=8` caps how many of these internal cycles happen per agent call. This is different from the outer 10-step orchestration loop. |
| **Receipt** | A confirmation record produced after every MCP action. Contains: action ID, which server was called, which tool, success/failure status, URL of the created resource, and timestamp. Every receipt is saved to the audit log. |
| **RSS feed** | A standardised web format that lets you subscribe to updates from a website (like news headlines) without checking the site manually. Yahoo Finance and Google News provide free RSS feeds for any stock ticker. |
| **SEC / 8-K filing** | The US Securities and Exchange Commission requires all public companies to file official reports. An 8-K is filed within four business days of any "material event" — earnings results, mergers, CEO changes, major lawsuits, or bankruptcy. It is one of the most market-moving document types. |
| **Sentiment score** | A number measuring the emotional tone of a news headline. Ranges from −1.0 (very negative) to +1.0 (very positive). 0 is neutral. A shift of more than 0.3 points from the 24-hour average is classified as a "news shock." |
| **Signal** | A raw data point that might indicate something interesting. Example: "NVDA's 1-minute return was +4.2%." Multiple signals can contribute to one anomaly. |
| **SQLite** | A lightweight database stored as a single file on your computer — no server or installation needed. Used here to store all signals, plans, actions, lessons, and the audit trail. |
| **Streamlit** | A Python library for building interactive web dashboards quickly. Used here to create the 4-pane real-time UI without needing a full web development stack. |
| **VaR (Value at Risk)** | A standard risk measure. "1-day 95% VaR of 3%" means: with 95% probability, the portfolio won't lose more than 3% in a single day. A VaR limit of 3% in the policies file means the system warns you (and proposes a hedge) when your estimated daily loss risk exceeds that level. |
| **VIX** | The CBOE Volatility Index — nicknamed the "fear gauge." Measures how much the options market expects the S&P 500 to move over the next 30 days. VIX above 25 signals elevated market anxiety. A single-day jump of 20%+ in the VIX is treated as a macro shock that affects all stocks in the watchlist. |
| **XBRL** | A structured data format used in SEC filings. It tags individual financial figures (revenue, earnings, debt, etc.) with standardised labels so software can read them directly, without having to parse the PDF. The Document Investigator reads XBRL data to detect fundamental drift. |

---

*Document version: Simplified & Revised — fixes signal count (7, not 6), corrects quiet-hours logic, clarifies cold-start baseline, explains duplicate suppression, specifies max 4 parallel agents, details the learning mechanism, adds agentic flow and architecture diagrams, financial API details, MCP explanation, agent handoff contracts, hackathon differentiation, and glossary.*
