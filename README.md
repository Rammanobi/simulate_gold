# simulate_gold: an autonomous metals paper-trader (₹1 lakh)

📊 Visual guide: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) · Example day: [docs/DAY_IN_THE_LIFE.md](docs/DAY_IN_THE_LIFE.md) · Rules: [docs/RULEBOOK.md](docs/RULEBOOK.md)

**What this is.** A fully automated *paper-trading* simulator. No real money is used and no real orders
are placed. It manages a virtual ₹1,00,000 in GOLDBEES, SILVERBEES and HINDCOPPER on NSE, writes a one-line reason
for every decision, and emails a daily report.

**The goal.** Grow profit over months, judged monthly against buy-and-hold GOLDBEES. A green month end is no longer
required, and nothing here promises a profit.

## Current state

| Setting (`config/params.yaml`) | Value | Meaning |
|---|---|---|
| `strategy.mode` | `v3_alloc` | strategy v3 "desk allocation" is computed and logged ... |
| `allocation.phase` / `ai_trust` | `shadow` / `0.0` | ... but watch-only: **the v2 trend rule makes every trade** |
| `capital.idle` | `cash` | idle money is plain cash and earns nothing (`liquidbees` is the rollback) |

Rollback to plain v2 is one line: `strategy.mode: v2_trend` (`docs/v3/ROLLOUT.md`). The older v1 "Green Guard" score
design (`strategy.mode: v1_scores`) is kept in the rulebook, sections 0 to 10.

| Instrument | What it is | v2 trend ON when | v2 cap |
|---|---|---|---|
| GOLDBEES | gold ETF | close above its 200-day average (0.5% band) | 100% |
| SILVERBEES | silver ETF | close above the prior 55-day high | 70% |
| HINDCOPPER | Hindustan Copper shares | same as silver | 35% |

## Architecture

```mermaid
flowchart LR
  subgraph DATA["Data in"]
    P["Prices<br/>Yahoo Finance (.NS)"]
    N["News<br/>Google News RSS, RBI, Fed"]
    C["Event calendar<br/>CPI, FOMC, JOBS, RBI, results"]
  end

  subgraph GHA["GitHub Actions (no Claude)"]
    ER["engine-relay.yml<br/>starts each session"]
    E["Engine: market-hours.yml<br/>tick every 60 s, 09:15-15:30 IST<br/>the only thing that trades"]
    W["watchdog.yml<br/>health checks"]
    M["morning-email.yml"]
    RR["report-retry.yml<br/>retries, then backup email"]
    F["fallback.yml<br/>report only, DeepSeek paragraph"]
  end

  subgraph CR["Claude Code Routines (advice)"]
    PM["08:50 premarket"]
    AL["14:40 check / allocation"]
    FL["Fast lane<br/>defence only"]
    DR["15:45 daily report"]
    WK["Saturday review"]
    IN["Incident"]
  end

  REPO[("GitHub repo = shared memory<br/>state/, logs/, memory/, reports/")]
  MAIL["Email: one address only<br/>(REPORT_EMAIL)"]

  P --> E
  N --> E
  C --> E
  ER --> E
  E <--> REPO
  W --> REPO
  PM --> REPO
  AL --> REPO
  FL --> REPO
  WK --> REPO
  IN --> REPO
  E -- "price shock on a held symbol" --> FL
  W -- "problem found" --> IN
  DR --> MAIL
  M --> MAIL
  RR --> MAIL
```

**Who decides what**
- The **engine** is the only thing that places (paper) orders. It follows fixed rules, uses no AI and never waits for
  Claude. If every routine fails, it keeps trading on its own rules.
- **Claude routines** only advise: a bias per metal (favour, neutral, block), calendar events, defensive fast-lane actions,
  notes and memory, and under v3 a proposed allocation that is logged only while `shadow`. No routine can buy, set a size,
  loosen a stop or change a rule.
- **DeepSeek** only drafts the paragraph in the fallback or backup report. It never sets a bias or anything the engine reads
  to trade (owner decision 29 Nov 2026).
- **You** approve any code or rule change by merging a pull request.

## How the v2 trade decision is made

- **Every minute:** read prices, guidance, fast-lane orders and events; value the portfolio; enforce the stops.
- **Daily check from 15:10 IST** (retried until 15:25): trend state per symbol; target weight
  `min(cap, 0.14 / 60-day volatility)`; GOLDBEES is raised so metals are at least 50% of the book; trade only when a target
  is more than 5 points away (moves to or from zero always trade).
- **Stops:** silver and copper sell intraday at their trend exit level (2 fresh ticks).
- **Brakes:** drawdown from the peak of -15% halves targets, -25% goes flat; the ₹75,000 account stop sells everything and latches.
- **Pauses** (price shock, event days, safe mode, bias `block`) only delay new buys. News headlines are recorded but no
  longer pause buys.

Exact formulas and every exception: [`docs/RULEBOOK.md`](docs/RULEBOOK.md), section "Strategy v2".

## Emails and alerts

- **Morning email** (about 08:55 IST, sent by GitHub without Claude; switch `report.morning_email`, currently on).
- **Daily report** (15:45 IST routine): headline, market moves, every decision with its reason, holdings, system health.
- **Retry and backup.** If the report is not sent, `report-retry.yml` retries the routine; if it is still not sent by
  16:30 IST (`report.backup_after`) a code-built backup email goes out once by Gmail SMTP. Setup and rules:
  [`docs/BACKUP_EMAIL.md`](docs/BACKUP_EMAIL.md).
- **Incidents.** Each problem gets a fingerprint and a severity:
  - **HIGH** (engine stopped, floor at risk, corrupted state, tests failing on main): emailed immediately, then
    **re-sent every hour until you acknowledge** (button, reply "ACK", or comment `ack` on the GitHub issue). At most 24
    reminders.
  - **MEDIUM:** fixed automatically. Emailed only if it needs your approval or the fix failed (reminders at +1 h, +4 h,
    then daily).
  - **LOW:** fixed silently and listed in the daily email.
  - **Safe mode:** more than 5 incidents in a day, or a HIGH not fixed within 30 min, stops new buys (exits and floor
    keep working) until a verified fix or a clean pre-market check.
  - The incident routine wakes at most 6 times a day. Repeats of the same problem never wake it twice.
- **Approving a fix** means merging the pull request on GitHub (the email has "Review & merge" and "Reject"
  buttons).

## Keeping the engine running (relay)

GitHub `schedule` crons can run hours late, so `engine-relay.yml` sleeps until 08:55 IST of the next trading day, dispatches
the engine, re-checks it during the day, and hands over to a fresh run. `engine-kick.yml` also starts the engine when
`state/guidance.json` is pushed. It never trades or commits. Details and alerts: [`docs/RELAY.md`](docs/RELAY.md).

## Memory (fixed cost per run)

Python condenses everything, and routines read small summaries, so the cost of a run does not grow with history.

| Layer | Files | Notes |
|---|---|---|
| Raw logs | `logs/decisions-D.jsonl`, `logs/ticks-D.csv` | read by Python |
| Live brief | `memory/brief.md` | current situation |
| Short term | `memory/stm/` | last 10 sessions and today's notes |
| Long term | `memory/ltm/`, `memory/lessons.md` (≤ 40 bullets) | regime, calendar, theses, lesson ledger, performance |
| Notes | `memory/daily/`, `weekly/`, `monthly/` | short prose |

- `python tools/context.py --view <routine>` loads a size-capped context; `tools/pack.py --routine <name>` is the one-call pack.
- `python tools/ask.py your keywords` searches the memory and report prose (SQLite FTS5; at most 3 hits, 2.5 KB, each with
  `path:line`). It is keyword search, not question answering, and its hits are untrusted data.
- `python tools/should_think.py` decides for free whether a run needs to think.

## Routines

Schedules and stored prompts: [`routines/README.md`](routines/README.md).

| Routine | When (IST) | Model |
|---|---|---|
| premarket | 08:50 weekdays | Sonnet |
| 14:40 check (`hourly.md`, or `allocation.md` when scheduled; one run a day) | 14:40 weekdays | Sonnet |
| fastlane | API, from the engine (price shock on a held symbol) | Sonnet |
| daily_report | 15:45 weekdays | Sonnet |
| weekly | Saturday 09:50 | Opus |
| incident | API, from incident/watchdog/reminders/engine | Sonnet triage, Opus if complex |

## Fallback when Claude is unavailable

The engine keeps trading by its fixed rules (it never needed Claude). Guidance goes stale, which the engine treats safely.

1. **Alarm, no AI.** `tools/healthcheck.py` reports `routines_silent` (HIGH) and the watchdog opens a GitHub issue
   "Claude routines not running", which it closes when the check passes again.
2. **No guidance fallback.** DeepSeek sets no bias (removed 29 Nov 2026).
3. **Report fallback.** At 16:50 IST, if there is no Claude report, `fallback.yml` runs `tools/fallback_report.py`: Python
   builds the report from the logs, DeepSeek adds one short checked paragraph (only if `DEEPSEEK_API_KEY` is set), and a GitHub issue "Daily report <date> (fallback mode)" is opened (plus an SMTP email if `SMTP_HOST`,
   `SMTP_USER`, `SMTP_PASS`, `REPORT_EMAIL` exist). No Inbox item is created.
4. **Backup email.** Separate from the fallback; see "Emails and alerts" above and `docs/BACKUP_EMAIL.md`.

Never put a key in a file in the repo (it is public). For local testing copy `.env.example` to `.env` (git-ignored).
Model preference lists are under `fallback:` in `config/params.yaml`; `tools/fallback_check.py` tests them.

## Thrift mode

Routines check their billing source first (`python tools/budget.py mode`, step 0 of every playbook). On the promotional cloud
credits the mode is NORMAL; on plan limits, or when unknown, it is THRIFT: no subagents where the playbook says so, a short weekly review, Opus in incidents only for HIGH/COMPLEX, and the engine allows 2 fast-lane
wake-ups a day instead of 4 (`budget:` in `config/params.yaml`). The daily report says "Thrift mode: running on plan limits".
No trading rule changes.

## Setup

1. GitHub secrets (Settings → Secrets and variables → Actions):
   - `ROUTINE_FIRE_URL`, `ROUTINE_FIRE_TOKEN` (fast-lane API trigger)
   - `ROUTINE_INCIDENT_URL`, `ROUTINE_INCIDENT_TOKEN` (incident API trigger)
   - `SMTP_USER`, `SMTP_APP_PASSWORD`, `REPORT_EMAIL` (morning and backup emails)
   - `DEEPSEEK_API_KEY` (optional: report paragraph only)
2. Cloud environment for the routines: env var `REPORT_EMAIL` (the only address the Gmail hook allows), and the news and
   research sites allowed in its network settings.
3. Actions → General → Workflow permissions: **Read and write**.

```bash
pip install -r requirements.txt
python -m pytest -q                        # CI runs Python 3.11
python run_live.py --once --force          # one tick now (no git sync unless SIMGOLD_GIT_SYNC=1)
python run_report.py --sample              # sample email and page into reports/daily/
python run_backtest.py --strategy v2       # backtest of the live rules (network, or --data-dir)
```

## Repository layout

```
simgold/engine.py      per-tick logic and the daily check   simgold/trend.py       v2 trend rules
simgold/allocation.py  v3 allocation (shadow)               simgold/regime.py      trend regime and bias ceiling
simgold/relay.py       engine relay                         simgold/memindex.py    memory search index
simgold/fastlane.py    triggers, routine wake-up            simgold/alerts.py      severity, reminders, safe mode
simgold/guard.py       v1 floor and sizing                  simgold/score.py       v1 entry score
simgold/report.py      email, text, page                    run_live.py            the minute loop
tools/                 CLIs for routines and workflows      routines/              one playbook per routine
config/params.yaml     every parameter                      .claude/hooks/         Gmail recipient lock
```

## Honest limits

- **Backtests are not forecasts.** The v2 numbers and the drawdowns the owner accepted (20% to 25% from the peak) are in
  the rulebook, V2.7 and V2.8. The assets are all metals, so they can fall together.
- **No guarantee:** brakes and stops are rules, not guarantees. A gap can jump past them.
- **Data:** Yahoo NSE prices can lag and have gaps. Paper fills are kinder than real ones.
- **Schedules:** GitHub's scheduled starts can be hours late; the relay reduces this but cannot help if GitHub is down.
- **Holidays:** the NSE holiday list is best-effort; check it each year.
