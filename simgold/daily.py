"""The "Daily view" (report.portfolio_style: DAILY): one plain model for the daily email and the dashboard page. Read-only.

`build()` returns a JSON-safe dict: status, money per metal + cash (the rounded parts add up to the rounded account value),
"what you should know", "do you need to do anything?" (from real health signals only) and the account-vs-only-gold series.
`email_html` / `email_text` draw it for Gmail (tables + inline CSS; no images, because the Gmail send tool takes no
attachments, so the chart is a table of bars). The dashboard page (docs/dashboard/template.html) draws the same dict from
logs/alldays.json ("daily"). Nothing here trades, and nothing here is written back to state.
"""
from __future__ import annotations

import datetime as dt
import html as _html
import json
import re
from pathlib import Path

from simgold import config, trend
from simgold.inboxlink import INBOX_LABEL
from simgold.market import is_trading_day

STYLE = "DAILY"
START = 100000.0
ACCOUNT_STOP = 75000.0
REPO_URL = "https://github.com/Rammanobi/simulate_gold/blob/main/"
METALS = (("GOLDBEES", "Gold", "GOLD", "unit"), ("SILVERBEES", "Silver", "SILVER", "unit"), ("HINDCOPPER", "Copper", "COPPER", "share"))
MORNING_HEALTH = Path("state") / "morning_health.json"
NO_FINAL_DAYS = 3                 # trading days without a saved final AI suggestion before it is called failing
MAX_POINTS = 4


# ------------------------------------------------------------------ small helpers
def _json(path: Path, default):
    try:
        v = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default
    return v if isinstance(v, type(default)) else default


def _num(x) -> float | None:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if v == v and abs(v) != float("inf") else None


def inr(n: float, places: int = 0) -> str:
    """₹1,00,000 style (Indian grouping), no sign."""
    s = f"{abs(float(n)):.{places}f}"
    whole, _, frac = s.partition(".")
    if len(whole) > 3:
        head, tail, parts = whole[:-3], whole[-3:], []
        while len(head) > 2:
            parts.insert(0, head[-2:])
            head = head[:-2]
        whole = ",".join(([head] if head else []) + parts + [tail])
    return "₹" + whole + (f".{frac}" if frac else "")


def day_month(d: str) -> str:
    x = dt.date.fromisoformat(d)
    return f"{x.day} {x.strftime('%b')}"


def _clean(s, limit: int = 220) -> str:
    """Data read from state files: one line, no links, bounded."""
    s = " ".join(str(s or "").split())
    s = re.sub(r"https?://\S+", "(link)", s)
    return s if len(s) <= limit else s[: limit - 1].rstrip() + "…"


def next_market_day(date: str, holidays: dict | None = None) -> str:
    d = dt.date.fromisoformat(date)
    for _ in range(20):
        d += dt.timedelta(days=1)
        if is_trading_day(d) and d.isoformat() not in (holidays or {}):
            break
    return f"{d.strftime('%A')} {d.day} {d.strftime('%b')}"


def _gain_words(gain: int) -> str:
    return f"↑ Gain {inr(gain)}" if gain > 0 else f"↓ Loss {inr(gain)}" if gain < 0 else "→ No gain or loss"


# ------------------------------------------------------------------ morning email record (written by tools/morning_email.py)
def record_morning(root: Path, date: str, sent: bool) -> None:
    """Keep the outcome of the morning send, so the daily view can say when it is failing (the claim marker is removed on failure)."""
    p = Path(root) / MORNING_HEALTH
    d = _json(p, {})
    if sent:
        d = {"last_sent": date, "failing_since": None, "failed_days": []}
    else:
        days = sorted(set([str(x) for x in d.get("failed_days") or []] + [date]))[-40:]
        d = {"last_sent": d.get("last_sent"), "failing_since": d.get("failing_since") or date, "failed_days": days}
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(d, indent=1) + "\n", encoding="utf-8")


# ------------------------------------------------------------------ health signals
def _signal(key, kind, title, sub, todo, happened, matters, steps, sources) -> dict:
    """kind: trading (the engine or the money), job (a helper job is failing), chore (something to add or check)."""
    return {"key": key, "kind": kind, "title": title, "sub": sub, "todo": todo,
            "detail": {"happened": happened, "matters": matters, "numbers": [], "steps": steps, "sources": sources}}


def _morning_signal(date: str, root: Path, params: dict) -> dict | None:
    if not (params.get("report") or {}).get("morning_email"):
        return None
    d = _json(root / MORNING_HEALTH, {})
    since = str(d.get("failing_since") or "")
    failed = [str(x) for x in d.get("failed_days") or [] if str(x) <= date]
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", since) or since > date or not failed:
        return None
    last = str(d.get("last_sent") or "")
    s = _signal("mail", "job", "Morning email is not arriving", f"Failing since {day_month(since)}", "Check the Gmail app password",
                f"The morning email job could not send on {len(failed)} market morning{'s' if len(failed) != 1 else ''}, "
                f"starting {day_month(since)}.",
                "You miss the morning summary. Trading is not affected.",
                ["Create a new app password at myaccount.google.com/apppasswords.",
                 "In GitHub, open the repo's Settings, then Secrets, then Actions, and update SMTP_APP_PASSWORD.",
                 "An old password is the usual cause, but check the morning-email run log first."],
                [["Email setup guide", "docs/BACKUP_EMAIL.md"], ["The job that sends it", ".github/workflows/morning-email.yml"]])
    s["detail"]["numbers"] = [["Last one sent", day_month(last) if re.fullmatch(r"\d{4}-\d{2}-\d{2}", last) else "not recorded"],
                              ["Mornings missed", str(len(failed))]]
    return s


def _ai_signal(date: str, root: Path, params: dict) -> dict | None:
    if str((params.get("strategy") or {}).get("mode")) != "v3_alloc" or str((params.get("allocation") or {}).get("phase")) == "off":
        return None
    sets = [x for x in _json(root / "memory" / "ltm" / "calibration.json", {}).get("sets") or []
            if isinstance(x, dict) and str(x.get("d", "")) <= date]
    if not sets:
        return None
    finals = [str(x["d"]) for x in sets if x.get("ph") == "f"]
    last = max(finals) if finals else ""
    missed = sorted({str(x.get("d")) for x in sets if str(x.get("d")) > last})
    if len(missed) < NO_FINAL_DAYS:
        return None
    s = _signal("ai", "job", "AI test is not saving its answers", f"No final suggestion for {len(missed)} market days",
                "Check the 14:40 allocation routine can save",
                f"No final AI suggestion has been saved since {day_month(last) if last else day_month(missed[0])}. "
                "Only morning drafts are on record.",
                "Your money is not affected: the AI is only being watched. But without saved answers there is nothing to judge it on.",
                ["On claude.ai, open the allocation routine and read its last run.",
                 "Check the repo is on the routine's list, with permission to push."],
                [["Latest saved suggestion", "state/allocation.json"], ["Record of saved suggestions", "memory/ltm/calibration.json"]])
    s["detail"]["numbers"] = [["Market days with a draft only", str(len(missed))], ["Final suggestions on record", str(len(finals))]]
    return s


def _alert_signal(a: dict, date: str) -> dict:
    step, cat, detail = str(a.get("step") or ""), str(a.get("category") or ""), _clean(a.get("detail"))
    src = [["Open warning", "state/alerts.json"]]
    if step == "holiday_calendar_missing":
        m = re.search(r"\b(20\d\d)\b", detail)
        year = m.group(1) if m else str(int(date[:4]) + 1)
        return _signal("holidays", "chore", f"Market holidays for {year} are missing", "Needed by 1 January",
                       f"Add the {year} market holidays", f"The system has no market holiday list for {year}.",
                       "It would treat market holidays as trading days, so dates and reminders would be wrong.",
                       [f"Get the official {year} holiday list from NSE.", "Ask Claude to add the dates to simgold/market.py."],
                       [["Holiday list in the code", "simgold/market.py"]] + src)
    words = (step or cat or "warning").replace("_", " ").replace("-", " ")
    trading = cat in ("engine_not_running", "data_source_down", "git_push_failed", "floor_breach", "state_corrupt") or \
        (str(a.get("component")) == "engine" and a.get("severity") == "high")
    if cat == "allocation_stuck":
        trading, words = True, "a holding stuck away from its target"
    kind = "trading" if trading else "job"
    return _signal("alert-" + re.sub(r"[^a-z0-9]+", "-", words.lower()).strip("-"), kind,
                   f"Open warning: {words}", "Raised by the system's own checks", f"Look at the warning: {words}",
                   detail or "A check raised a warning with no more detail.", "It stays open until the check passes again.",
                   ["Ask Claude to look into this warning."], src)


def signals(date: str, root: Path, total: float, params: dict | None = None) -> list[dict]:
    """Every current problem, from state files only. An empty list means no check found anything."""
    root = Path(root)
    params = params if params is not None else config.load_params()
    out = []
    pf = _json(root / "state" / "portfolio.json", {})
    stop_src = [["Holdings and cash", "state/portfolio.json"], ["The rules", "docs/RULEBOOK.md"]]
    if (pf.get("cooldowns") or {}).get("account_stop_latched") or total <= ACCOUNT_STOP:
        out.append(_signal("stop", "trading", "The account stop was hit", "Everything is sold and buying is halted",
                           "Decide whether to restart buying",
                           f"The account reached the {inr(ACCOUNT_STOP)} stop.", "Nothing more is bought until you clear the stop.",
                           ["Read the rules on the account stop before clearing it."], stop_src))
    level = int(_num((((pf.get("runtime") or {}).get("v2") or {}).get("brake") or {}).get("level")) or 0)
    if level:
        s = _signal("brake", "trading", "The loss brake is on",
                    "Holdings are cut to half size" if level == 1 else "Everything is sold for now", None,
                    f"The account fell far enough below its peak for brake level {level}.",
                    "The system is holding less to limit further loss. It does this by itself.", [], stop_src)
        out.append(s)
    safe = _json(root / "state" / "safe_mode.json", {})
    if safe.get("on"):
        out.append(_signal("safe", "trading", "Safe mode is on", "New buying is paused", "Check why safe mode is on",
                           _clean(safe.get("reason")) or "The system switched itself to safe mode.",
                           "No new buys happen while it is on.", ["Ask Claude to look into the incident."],
                           [["Safe mode record", "state/safe_mode.json"]]))
    alerts = _json(root / "state" / "alerts.json", {}).get("alerts")
    for a in (alerts.values() if isinstance(alerts, dict) else []):
        if not isinstance(a, dict) or a.get("status") != "open" or a.get("acked") or a.get("severity") == "low":
            continue
        if a.get("category") == "system_unstable":          # safe mode has its own line above
            continue
        out.append(_alert_signal(a, date))
    for fn in (_ai_signal, _morning_signal):
        s = fn(date, root, params)
        if s:
            out.append(s)
    order = {"trading": 0, "job": 1, "chore": 2}
    return sorted(out, key=lambda s: order[s["kind"]])


def health_line(sigs: list[dict], engine_seen: bool) -> str:
    if any(s["kind"] == "trading" for s in sigs):
        return "Trading needs attention. See below."
    jobs = sum(1 for s in sigs if s["kind"] == "job")
    head = "Trading works" if engine_seen else "No price checks are recorded for this day"
    if jobs:
        return f"{head}, but {jobs} helper job{'s are' if jobs != 1 else ' is'} failing."
    return f"{head}. No failing jobs found."


# ------------------------------------------------------------------ comparison, trend, money
def compare_series(days: list[dict], date: str, total: float, gold_now: float | None) -> dict | None:
    """Account vs "all of it in GOLDBEES", both from the same value on the first day that has a gold price (no costs)."""
    pts = []
    for d in days:
        g = _num(((d.get("prices") or {}).get("GOLDBEES") or {}).get("close"))
        v = _num(d.get("close_value"))
        if d.get("date", "9") < date and g and v:
            pts.append((d["date"], v, g))
    today = next((d for d in days if d.get("date") == date), None)
    g = gold_now or _num((((today or {}).get("prices") or {}).get("GOLDBEES") or {}).get("close"))
    if g:
        pts.append((date, total, g))
    if len(pts) < 2:
        return None
    since, base, g0 = pts[0]
    rows = [[d, round(v, 2), round(base * x / g0, 2)] for d, v, x in pts]
    you, gold = rows[-1][1], rows[-1][2]
    if abs(you - gold) < 1:
        title = "About the same as holding only gold"
    elif you > gold:
        title = "You lost less than holding only gold" if you < base else "You did better than holding only gold"
    else:
        title = "Holding only gold would have done better"
    return {"title": title, "sub": f"Compared since {day_month(since)}", "since": since, "base": round(base, 2),
            "you": you, "gold": gold, "rows": rows}


def checkpoints(cmp: dict) -> list[list]:
    """The bars of the email chart: the start, each month's last day and the latest day (at most 6 rows)."""
    rows = cmp["rows"]
    ends = [r for r, nxt in zip(rows, rows[1:]) if r[0][:7] != nxt[0][:7]]
    ends = [r for r in ends if r[0] != rows[0][0]][-4:]
    return [rows[0]] + ends + [rows[-1]]


def _trend_word(sym: str, state: str | None, label: str | None) -> tuple[str, str]:
    if state == "ON":
        return "▲", "Rising"
    if label == "DOWN":
        return "▼", "Falling"
    if state or label:
        return "▬", "No clear trend"
    return "", "Trend not known"


def _price_time(date: str, root: Path) -> str:
    last = ""
    try:
        for line in (root / "logs" / f"ticks-{date}.csv").read_text(encoding="utf-8", errors="replace").splitlines()[1:]:
            t = line.split(",", 1)[0]
            if re.match(r"\d\d:\d\d", t):
                last = t[:5]
    except OSError:
        pass
    if not last:
        lp = _json(root / "state" / "last_prices.json", {})
        ts = [str(v.get("ts", "")) for v in lp.values() if isinstance(v, dict) and str(v.get("ts", "")).startswith(date)]
        last = max(ts)[11:16] if ts else ""
    return f"Prices at {day_month(date)}, {last}" if last else f"Latest saved prices, {day_month(date)}"


# ------------------------------------------------------------------ the model
def build(date: str, root: Path, *, total: float, prev_total: float | None, prev_date: str | None, holdings: list[dict],
          prices: dict, cash: float, trades: list[dict], targets: list[dict] | None, days: list[dict] | None = None,
          holidays: dict | None = None, params: dict | None = None) -> dict:
    """holdings: [{symbol, units, invested, value}] of what is held now; prices: {symbol: price}; trades: today's
    [{side, symbol, qty, price}]; targets: the trend check's [{symbol, state}]; days: logs/alldays.json day records."""
    root = Path(root)
    params = params if params is not None else config.load_params()
    if days is None:
        days = _json(root / "logs" / "alldays.json", {}).get("days") or []
    prevday = next((d for d in reversed(days) if d.get("date", "9") < date), None)
    prev_px = {s: _num((((prevday or {}).get("prices") or {}).get(s) or {}).get("close")) for s, *_ in METALS}
    held = {h["symbol"]: h for h in holdings if (h.get("units") or 0) > 0}
    regime = _json(root / "memory" / "ltm" / "regime.json", {}).get("metals") or {}
    states = {t.get("symbol"): str(t.get("state") or "").upper() or None for t in targets or []}
    total_r = int(round(total))

    money, metals, worth_sum = [], [], 0
    for sym, name, key, unit in METALS:
        px = _num(prices.get(sym))
        reg = regime.get(key) if isinstance(regime.get(key), dict) else {}
        arrow, word = _trend_word(sym, states.get(sym), reg.get("label"))
        chg = (px / prev_px[sym] - 1) * 100 if px and prev_px.get(sym) else None
        today = "No price change known" if chg is None else "Flat today" if abs(chg) < 0.1 else f"Up {chg:.1f}% today" if chg > 0 \
            else f"Down {abs(chg):.1f}% today"
        row = {"symbol": sym, "name": name, "arrow": arrow, "trend": word, "held": sym in held}
        if sym in held:
            h = held[sym]
            worth, put = int(round(h["value"])), int(round(h["invested"]))
            worth_sum += worth
            n = int(h["units"])
            row.update({"units": n, "price": px, "worth": worth, "put": put, "gain": worth - put,
                        "line": f"{n:,} {unit}{'s' if n != 1 else ''}" + (f", now {inr(px, 2)} each" if px else ""),
                        "right": f"Worth {inr(worth)}", "right2": f"You put in {inr(put)}", "gain_text": _gain_words(worth - put)})
        else:
            row.update({"units": 0, "price": px, "line": f"Now {inr(px, 2)} a {unit}" if px else "No price saved",
                        "right": "Nothing invested", "right2": "", "gain_text": ""})
        share = held[sym]["value"] / total * 100 if sym in held and total else 0
        row["extra"] = today + (f" · {share:.0f}% of your money" if sym in held else "")
        money.append(row)
        metals.append({"name": name, "arrow": arrow, "trend": word, "today": today,
                       "own": f"{share:.0f}% of your money" if sym in held else "Not owned", "chg": chg})
    cash_r = total_r - worth_sum            # the rounding paise sit in cash, so the lines always add up to the account value

    diff_start = total_r - int(START)
    headline = (f"Above your start of {inr(START)}" if total > START and diff_start > 0 else
                f"Below your start of {inr(START)}" if diff_start < 0 else f"At your start of {inr(START)}")
    if prev_total is not None and prev_date:
        move = total_r - int(round(prev_total))
        since = "yesterday" if (dt.date.fromisoformat(date) - dt.date.fromisoformat(prev_date)).days == 1 else day_month(prev_date)
        change = f"↑ Up {inr(move)} since {since}" if move > 0 else f"↓ Down {inr(move)} since {since}" if move < 0 else f"→ No change since {since}"
    else:
        move, change = 0, ""

    sigs = signals(date, root, total, params)
    engine_seen = (root / "logs" / f"ticks-{date}.csv").exists()
    verbs = {"BUY": "Bought", "SELL": "Sold"}
    trade_words = [f"{verbs[t['side']]} {t['qty']} {next((n for s, n, *_ in METALS if s == t['symbol']), t['symbol']).lower()} at "
                   f"{inr(t['price'], 2)}" for t in trades if t.get("side") in verbs and t.get("price")]
    cmp = compare_series(days, date, total, _num(prices.get("GOLDBEES")))

    money_src = [["Today's full report", f"reports/daily/{date}.txt"], ["Holdings and cash", "state/portfolio.json"]]
    money_numbers = []
    for r in money:
        if r["held"]:
            money_numbers += [[f"You put into {r['name'].lower()}, with fees", inr(r["put"])], [f"{r['name']} is worth now", inr(r["worth"])]]
    money_numbers += [["Cash", inr(cash_r)], ["Account value", inr(total_r)], ["Difference from your start", _gain_words(diff_start)]]
    details = {"today": {"title": "Your money today", "happened": (f"{change}. " if change else "")
                         + ("; ".join(trade_words) + "." if trade_words else "Nothing was bought or sold."),
                         "matters": f"The account started with {inr(START)}. If it falls far enough, the system cuts back by itself.",
                         "numbers": money_numbers, "steps": [], "sources": money_src}}

    points = []
    for s in sigs:
        if s["kind"] == "trading":
            points.append({"key": s["key"], "title": s["title"], "sub": s["sub"]})
    if trade_words:
        points.append({"key": "today", "title": "There were trades today", "sub": "; ".join(trade_words)})
    greg = regime.get("GOLD") if isinstance(regime.get("GOLD"), dict) else {}
    gold = money[0]
    if gold["trend"] != "Trend not known":
        up_today = (metals[0]["chg"] or 0) >= 0.1
        since = str(greg.get("since") or "")
        since_txt = day_month(since) if re.fullmatch(r"\d{4}-\d{2}-\d{2}", since) and since <= date else ""
        if gold["trend"] == "Falling":
            title, sub = "Gold trend is still down", (f"Falling since {since_txt}" if since_txt else "Falling") + (", though up today" if up_today else "")
        elif gold["trend"] == "Rising":
            title, sub = "Gold trend is up", "Rising by the daily trend check"
        else:
            title, sub = "Gold has no clear trend", "Neither rising nor falling clearly"
        points.append({"key": "trend", "title": title, "sub": sub})
        details["trend"] = {"title": title, "happened": f"{sub}. " + " ".join(f"{m['name']}: {m['trend'].lower()}." for m in metals[1:]),
                            "matters": "The system adds to a metal only when its trend turns up.",
                            "numbers": [[f"{r['name']} price", inr(r["price"], 2)] for r in money if r["price"]], "steps": [],
                            "sources": [["How the trend is decided", "docs/RULEBOOK.md"], ["Trend record", "memory/ltm/regime.json"]]}
    for s in sigs:
        if s["kind"] == "job":
            points.append({"key": s["key"], "title": s["title"], "sub": s["sub"]})
    points = points[:MAX_POINTS]
    todos = [{"key": s["key"], "text": s["todo"]} for s in sigs if s["todo"]]
    for s in sigs:
        details[s["key"]] = {"title": s["title"], **s["detail"]}
    if cmp:
        details["gold"] = {"title": cmp["title"],
                           "happened": f"If all your money had been in gold since {day_month(cmp['since'])}, you would have "
                                       f"{inr(cmp['gold'])}. You have {inr(cmp['you'])}.",
                           "matters": "This shows whether the system is doing better than just holding gold. It can change.",
                           "numbers": [[f"Account on {day_month(cmp['since'])}", inr(cmp["base"])], ["If it was all gold", inr(cmp["gold"])],
                                       ["Your account", inr(cmp["you"])], ["Difference", inr(cmp["you"] - cmp["gold"])]],
                           "steps": [], "sources": [["Daily values and prices", "logs/alldays.json"]]}

    return {"date": date, "label": day_month(date), "start": START, "total": total_r, "cash": cash_r,
            "headline": headline, "change": change, "health": health_line(sigs, engine_seen),
            "price_time": _price_time(date, root), "money": money, "metals": metals,
            "trades_line": "; ".join(trade_words) if trade_words else "No trades today",
            "points": points, "todo_title": f"Yes, {len(todos)} thing{'s' if len(todos) != 1 else ''}" if todos else "No, nothing to do",
            "todos": todos, "compare": cmp, "details": details, "next": f"Next market day: {next_market_day(date, holidays)}."}


def from_report(day: dict, date: str, root: Path, holidays: dict | None = None) -> dict | None:
    """The model for the daily report, from its money_summary (one definition of every money figure)."""
    ms = day.get("money_summary")
    if not ms or day.get("closed"):
        return None
    rows = ms["funds"]["rows"]
    holdings = [{"symbol": r["symbol"], "units": r["units"], "invested": r["invested"], "value": r["value"]}
                for r in rows if r["kind"] == "fund" and r.get("held")]
    prices = {r["symbol"]: r.get("price") for r in rows if r["kind"] == "fund"}
    trades = [d for d in day.get("decisions", []) if d.get("action") in ("BUY", "SELL")]
    return build(date, root, total=ms["total_now"], prev_total=ms["prev_close"], prev_date=ms.get("prev_close_date"),
                 holdings=holdings, prices=prices, cash=ms["cash"], trades=trades, targets=day.get("targets"), holidays=holidays)


def from_alldays(data: dict, root: Path) -> dict | None:
    """The model for the dashboard page, from the alldays document's latest day."""
    days = data.get("days") or []
    if not days:
        return None
    last = days[-1]
    targets = []
    for d in reversed(days):
        doc = _json(Path(root) / "logs" / f"dashboard-{d['date']}.json", {})
        if doc.get("targets"):
            targets = [{"symbol": t.get("symbol"), "state": t.get("state") or t.get("trend")} for t in doc["targets"]]
            break
    return build(last["date"], root, total=last["close_value"],
                 prev_total=days[-2]["close_value"] if len(days) > 1 else None, prev_date=days[-2]["date"] if len(days) > 1 else None,
                 holdings=[{"symbol": h["symbol"], "units": h["qty"], "invested": h["cost"], "value": h["value"]} for h in last["holdings"]],
                 prices={s: (last["prices"].get(s) or {}).get("close") for s, *_ in METALS}, cash=last["cash_value"],
                 trades=last["trades"], targets=targets, days=days)


# ------------------------------------------------------------------ email (tables + inline CSS only)
FONT = "font-family:Arial,Helvetica,sans-serif;"
INK, MUTED, RED, LINE = "#1a202c", "#566072", "#c62828", "#cbd0dc"
BLUE, GREY, TRACK = "#257de0", "#8a8f98", "#e9ebf0"
_T = '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0">'


def _e(s) -> str:
    return _html.escape(str(s), quote=True)


def source_url(model: dict, key: str) -> str:
    d = model["details"].get(key) or model["details"]["today"]
    return REPO_URL + d["sources"][0][1]


def _more(model, key) -> str:
    return (f'<a href="{_e(source_url(model, key))}" style="color:{RED};font-weight:bold;text-decoration:none;white-space:nowrap;">'
            f'Read more &rarr;</a>')


def _row(left: str, right: str, style: str = "") -> str:
    return (f'<tr><td valign="top" style="{FONT}font-size:14px;line-height:21px;color:{INK};{style}">{left}</td>'
            f'<td align="right" valign="top" style="{FONT}font-size:14px;line-height:21px;color:{INK};padding-left:8px;{style}">{right}</td></tr>')


def _box(inner: str, bg: str = "#ffffff", border: str = LINE) -> str:
    return (f'<tr><td bgcolor="{bg}" style="{FONT}background-color:{bg};border:2px solid {border};border-radius:12px;padding:10px 14px;color:{INK};">'
            f'{inner}</td></tr><tr><td style="height:8px;line-height:8px;font-size:0;">&nbsp;</td></tr>')


def _title(text: str, size: int = 16) -> str:
    return f'<div style="{FONT}font-size:{size}px;line-height:{size + 7}px;font-weight:bold;color:{INK};">{_e(text)}</div>'


def _heading(text: str) -> str:
    return f'<tr><td style="{FONT}font-size:17px;line-height:24px;font-weight:bold;color:{INK};padding:8px 2px;">{_e(text)}</td></tr>'


def _bar(value: float, vmax: float, color: str) -> str:
    w = max(1, min(100, round(value / vmax * 100))) if vmax > 0 else 1
    cell = f'<td width="{w}%" bgcolor="{color}" style="background-color:{color};height:12px;font-size:0;line-height:0;">&nbsp;</td>'
    rest = f'<td width="{100 - w}%" bgcolor="{TRACK}" style="background-color:{TRACK};height:12px;font-size:0;line-height:0;">&nbsp;</td>' if w < 100 else ""
    return f"{_T}<tr>{cell}{rest}</tr></table>"


def chart_html(cmp: dict) -> str:
    """Bars from zero (never a cut axis): account (blue) and only-gold (grey) at the start, month ends and today."""
    pts = checkpoints(cmp)
    vmax = max(max(r[1], r[2]) for r in pts)
    out = (f'<div style="{FONT}font-size:13px;line-height:19px;color:{MUTED};padding:4px 0;">'
           f'<span style="color:{BLUE};font-weight:bold;">Blue: your account</span> &nbsp; '
           f'<span style="color:#5f646d;font-weight:bold;">Grey: only gold</span></div>{_T}')
    for d, you, gold in pts:
        for i, (v, col) in enumerate(((you, BLUE), (gold, GREY))):
            label = _e(day_month(d)) if i == 0 else ""
            pad = "padding-top:6px;" if i == 0 else "padding-top:2px;"
            out += (f'<tr><td width="50" style="{FONT}font-size:13px;color:{MUTED};{pad}white-space:nowrap;">{label}</td>'
                    f'<td style="{pad}">{_bar(v, vmax, col)}</td>'
                    f'<td width="70" align="right" style="{FONT}font-size:13px;color:{INK};{pad}white-space:nowrap;">{inr(v)}</td></tr>')
    return out + "</table>"


def email_html(model: dict, link: str | None = None, sample: bool = False, inbox: str | None = None) -> str:
    m = model
    status = (_title(m["headline"], 19)
              + f'<div style="font-size:16px;line-height:25px;">Value {inr(m["total"])} &nbsp;{_e(m["change"])}</div>'
              + f'<div style="font-size:14px;line-height:22px;">{_e(m["health"])}</div>')

    money = _T + _row('<b style="font-size:16px;">Your money</b>', f'<span style="font-size:13px;color:{MUTED};">{_e(m["price_time"])}</span>')
    top = "border-top:1px solid #e1e4eb;padding-top:5px;"
    for r in m["money"]:
        money += _row(f'<b>{_e(r["name"])}</b> <span style="color:{MUTED};">&nbsp;{r["arrow"]} {_e(r["trend"])}</span>', f'<b>{_e(r["right"])}</b>', top)
        money += _row(f'<span style="color:{MUTED};">{_e(r["line"])}</span>', f'<span style="color:{MUTED};">{_e(r["right2"])}</span>')
        if r["gain_text"]:
            money += _row("", f'<b>{_e(r["gain_text"])}</b>')
        money += _row(f'<span style="color:{MUTED};">{_e(r["extra"])}</span>', "")
    money += _row("<b>Cash</b>", f'<b>{inr(m["cash"])}</b>', top)
    money += _row("<b>Account value</b>", f'<b>{inr(m["total"])}</b>', top)
    money += _row(f'<span style="color:{MUTED};">{_e(m["trades_line"])}</span>', _more(m, "today")) + "</table>"

    if m["points"]:
        points = "".join(_box(_title(f'{i}. {p["title"]}') + _T + _row(f'<span style="color:{MUTED};">{_e(p["sub"])}</span>', _more(m, p["key"])) + "</table>")
                         for i, p in enumerate(m["points"], 1))
    else:
        points = _box(_title("Nothing unusual to report"))
    todo = _title(m["todo_title"])
    if m["todos"]:
        todo += _T + "".join(_row("&bull; " + _e(t["text"]), _more(m, t["key"])) for t in m["todos"]) + "</table>"

    cmp = ""
    if m.get("compare"):
        c = m["compare"]
        cmp = _box(_title(c["title"]) + _T + _row(f'<span style="color:{MUTED};">{_e(c["sub"])}</span>', _more(m, "gold")) + "</table>" + chart_html(c))
    button = ""
    if link:
        button = (f'<tr><td align="center" bgcolor="#1f5fae" style="background-color:#1f5fae;border-radius:10px;"><a href="{_e(link)}" '
                  f'style="{FONT}display:block;padding:13px;font-size:16px;font-weight:bold;color:#ffffff;text-decoration:none;">Open dashboard</a></td></tr>')
    if inbox:
        button += (f'<tr><td align="center" style="{FONT}padding:12px 0 0;font-size:15px;line-height:22px;"><a href="{_e(inbox)}" '
                   f'style="color:{INK};font-weight:bold;">{_e(INBOX_LABEL)}</a></td></tr>')
    badge = " (SAMPLE)" if sample else ""
    return (
        '<!DOCTYPE html>\n<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
        f'<meta name="color-scheme" content="light"><title>Metals Daybook · {_e(m["label"])}</title></head>\n'
        '<body style="margin:0;padding:0;background-color:#f7f8fb;">\n'
        f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" bgcolor="#f7f8fb"><tr><td align="center" style="padding:14px 8px;">\n'
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="max-width:480px;">\n'
        f'<tr><td style="padding:0 2px 10px;">{_T}<tr><td style="{FONT}font-size:21px;font-weight:bold;color:{INK};">Daily view, {_e(m["label"])}{badge}</td>'
        f'<td align="right" style="{FONT}font-size:13px;color:{MUTED};">Pretend money</td></tr></table></td></tr>\n'
        + _box(status, "#fff4dc", "#a86a00") + _box(money)
        + _heading("What you should know") + points
        + _heading("Do you need to do anything?") + _box(todo, "#edf1f6", "#475569") + cmp + button
        + f'<tr><td align="center" style="{FONT}font-size:13px;line-height:20px;color:{MUTED};padding:12px 0 0;">{_e(m["next"])}<br>'
        'Metals Daybook · paper trading, no real money.</td></tr>\n</table></td></tr></table></body></html>\n')


def email_text(model: dict, link: str | None = None, sample: bool = False, inbox: str | None = None) -> str:
    m = model
    L = [f"METALS DAYBOOK · Daily view, {m['label']} (pretend money)" + (" (sample)" if sample else ""), "",
         m["headline"], f"Value {inr(m['total'])}  {m['change']}".rstrip(), m["health"], "", f"YOUR MONEY ({m['price_time']})"]
    for r in m["money"]:
        L.append(f"{r['name']} {r['arrow']} {r['trend']}: {r['right']}" + (f"; {r['right2']}; {r['gain_text']}" if r["held"] else ""))
        L.append(f"  {r['line']}; {r['extra']}")
    L += [f"Cash: {inr(m['cash'])}", f"Account value: {inr(m['total'])}", m["trades_line"], "", "WHAT YOU SHOULD KNOW"]
    L += [f"{i}. {p['title']}. {p['sub']}. Read more: {source_url(m, p['key'])}" for i, p in enumerate(m["points"], 1)] or ["Nothing unusual to report."]
    L += ["", "DO YOU NEED TO DO ANYTHING?", m["todo_title"]]
    L += [f"- {t['text']}. Read more: {source_url(m, t['key'])}" for t in m["todos"]]
    if m.get("compare"):
        c = m["compare"]
        L += ["", c["title"].upper(), f"{c['sub']}. Your account {inr(c['you'])}; only gold {inr(c['gold'])}."]
    if link:
        L += ["", f"Open dashboard: {link}"]
    if inbox:
        L += ["", f"{INBOX_LABEL}: {inbox}"]
    L += ["", m["next"], "Paper trading, no real money."]
    return "\n".join(L)
