#!/usr/bin/env python3
"""Weekly scorecard (markdown, about 20 lines) from repo data only. Paper trading; read-only, no AI, no network.

  python tools/scorecard.py [--week 2026-W52] [--ref HEAD]      # default: the current ISO week (IST)

Sources: state/equity.csv and logs/ticks-*.csv (through simgold/evaluate.py), memory/ltm/calibration.json and the ALLOC
records in logs/decisions-*.jsonl (watch-only proposals), logs/twins-*.csv with state/twins.json, and git commit subjects
`routine(<name>): ...` on --ref. Nothing is written; missing data is reported as missing.

A "real final proposal" is a FINAL with weights (a hold-default row has none). It is compared with the v2 rule's targets
of the same day on the NEXT trading day's close-to-close return (the final is written intraday, so its own day is not
used), before costs; the weight not invested counts as cash earning nothing.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from collections import Counter
from datetime import date, datetime, timedelta
from pathlib import Path

from _common import ROOT, iso_day, parse_now, utf8_stdout

import calibration
from simgold import evaluate, market, twins

SYMS = evaluate.SYMS


def _pc(x) -> str:
    return "n/a" if x is None else f"{x:+.2f}%"


def _week_of(d: date) -> str:
    y, w, _ = d.isocalendar()
    return f"{y}-W{w:02d}"


def account_lines(root: Path, days: list[date], closes: dict) -> list[str]:
    eq = [(d, v) for d, v in evaluate.load_equity(root) if d <= days[-1]]
    rows = [(d, v) for d, v in eq if d >= days[0]]
    if not rows:
        return ["- No equity rows in this week."]
    prior = [x for x in eq if x[0] < days[0]]
    out = []
    for label, base in (("This week", prior[-1] if prior else rows[0]), ("Since start", eq[0])):
        end = eq[-1]
        gold = evaluate._bench("GOLDBEES", "GOLDBEES", None, base[0], end[0], closes)
        acct = (end[1] / base[1] - 1) * 100
        line = f"- {label} ({base[0]} to {end[0]}): account {_pc(acct)} (Rs {end[1]:,.0f})"
        # compare over the benchmark's own window, as tools/evaluate.py does
        s0 = evaluate.at_or_before(eq, iso_day(gold["start_date"])) if gold["available"] else None
        s1 = evaluate.at_or_before(eq, iso_day(gold["end_date"])) if gold["available"] else None
        if not (s0 and s1):
            line += f"; GOLDBEES: {gold.get('note', 'no matching account value')}"
        else:
            acct_w = (s1[1] / s0[1] - 1) * 100
            if (gold["start_date"], gold["end_date"]) != (base[0].isoformat(), end[0].isoformat()):
                line += f". Against gold only {gold['start_date']} to {gold['end_date']} (recorded closes): account {_pc(acct_w)}"
            line += f"; GOLDBEES {_pc(gold['return_pct'])}; excess {_pc(acct_w - gold['return_pct'])}"
        out.append(line)
    return out


def watch_only(root: Path, last: date) -> tuple[dict[date, dict | None], dict[date, dict]]:
    """(watch-only day -> v2 targets or None, day -> real final proposal weights), up to and including `last`."""
    days: dict[date, dict | None] = {}
    finals: dict[date, dict] = {}
    for p in sorted((root / "logs").glob("decisions-*.jsonl")):
        try:
            d = iso_day(p.stem.removeprefix("decisions-"))
        except ValueError:
            continue
        if d > last:
            continue
        for r in calibration._alloc_records(root, d.isoformat()):
            if not str(r.get("alloc_mode", "")).startswith("shadow"):
                continue
            days[d] = r.get("v2_targets") or days.get(d)
            a = r["alloc"]
            if a.get("advice") == "final" and isinstance(a.get("proposal"), dict):
                finals[d] = a["proposal"]
    for s in calibration.load(root)["sets"]:       # repair=False: never writes
        d = iso_day(s["d"])
        if d > last:
            continue
        days.setdefault(d, None)
        if s["ph"] == "f" and s.get("w") is not None:
            finals[d] = dict(zip(calibration.SYMS, s["w"]))
    return days, finals


def _next_day_return(closes: dict, d: date, weights: dict):
    """(next trading day, return in % of `weights` from d's close to that day's close), or None when a close is missing."""
    n = market.add_trading_days(d, 1)
    if d not in closes or n not in closes:
        return None
    tot = 0.0
    for s in SYMS:
        w = float(weights.get(s) or 0.0)
        if w:
            if s not in closes[d] or s not in closes[n]:
                return None
            tot += w * (closes[n][s] / closes[d][s] - 1)
    return n, tot * 100


def _mix(w: dict) -> str:
    return "/".join(f"{100 * float(w.get(s) or 0):.0f}" for s in SYMS)


def proposal_lines(root: Path, days: list[date], closes: dict) -> list[str]:
    seen, finals = watch_only(root, days[-1])
    wk = [d for d in sorted(seen) if d >= days[0]]
    wf = [d for d in sorted(finals) if d >= days[0]]
    out = [f"- Watch-only days with a real final proposal: {len(wf)} of {len(wk)} this week, "
           f"{len(finals)} of {len(seen)} since watch-only began" + (f" ({min(seen)})." if seen else ".")]
    if not finals:
        out.append("- No real proposals yet, so there is nothing to compare with the v2 rule.")
        return out
    if not wf:
        out.append("- No real proposals this week.")
    for d in wf:                                    # weights are GOLD/SILVER/COPPER in percent
        v2 = seen.get(d)
        line = f"- {d}: AI {_mix(finals[d])} vs v2 {_mix(v2) if v2 is not None else 'not recorded'}"
        a = _next_day_return(closes, d, finals[d])
        b = _next_day_return(closes, d, v2) if v2 is not None else None
        out.append(line + (f"; next day ({a[0]}) AI {_pc(a[1])}, v2 {_pc(b[1])}" if a and b else "; next-day result n/a"))
    scored = [(d, _next_day_return(closes, d, finals[d]), _next_day_return(closes, d, seen[d]))
              for d in sorted(finals) if seen.get(d) is not None]
    diffs = [a[1] - b[1] for _, a, b in scored if a and b]
    if diffs:
        out.append(f"- All {len(diffs)} scorable final(s): AI minus v2, sum of one-day returns "
                   f"{sum(diffs):+.2f} points (before costs).")
    return out


def twin_line(root: Path, last: date) -> str:
    """Shadow books at the last twin day of the period: T0 mirrors the real book, T1 is the rule default. No AI in either."""
    try:
        books = json.loads((root / "state" / "twins.json").read_text(encoding="utf-8"))["books"]
        rows = [r for r in twins.read_rows(root / "logs") if r["date"] <= last.isoformat()]
        day = max(r["date"] for r in rows)
        got = {r["twin"]: (float(r["value"]) / float(books[r["twin"]]["start_value"]) - 1) * 100
               for r in rows if r["date"] == day and r["twin"] in ("T0", "T1")}
        return f"- Shadow twins, start to {day} (no AI in either): real-book mirror {_pc(got['T0'])}, rule default {_pc(got['T1'])}."
    except (OSError, ValueError, KeyError, TypeError, ZeroDivisionError):
        return "- Shadow twins: no data."


def _git(root: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, check=True,
                          encoding="utf-8", errors="replace").stdout


def routine_runs(root: Path, ref: str) -> dict[date, Counter]:
    """day -> Counter of routine names, from commit subjects. The day is the date in the subject, else the IST commit date."""
    out: dict[date, Counter] = {}
    for line in _git(root, "log", ref, "--grep=^routine(", "--format=%cI%x09%s", "--").splitlines():
        when, _, subject = line.partition("\t")
        if not subject.startswith("routine(") or "):" not in subject:
            continue
        name, rest = subject[len("routine("):].split("):", 1)
        try:
            d = iso_day(rest.split()[0])
        except (ValueError, IndexError):
            d = datetime.fromisoformat(when.replace("Z", "+00:00")).astimezone(market.IST).date()
        out.setdefault(d, Counter())[name] += 1
    return out


def routine_lines(root: Path, ref: str, days: list[date], today: date) -> list[str]:
    monday = days[0]
    try:
        runs = routine_runs(root, ref)
        shallow = _git(root, "rev-parse", "--is-shallow-repository").strip() == "true"
    except (OSError, subprocess.CalledProcessError, ValueError):
        return ["- git log unavailable: routine runs unknown."]
    fmt = lambda c: ", ".join(f"{k} x{n}" if n > 1 else k for k, n in sorted(c.items()))      # noqa: E731
    out = [f"- {d:%a %d %b}: {fmt(runs[d]) if d in runs else 'none committed'}"
           for d in days if market.is_trading_day(d) and d <= today]
    other = [monday + timedelta(days=i) for i in range(7)]
    other = [f"{d:%a %d %b}: {fmt(runs[d])}" for d in other if d in runs and d <= today and not market.is_trading_day(d)]
    if other:
        out.append("- Non-trading days: " + "; ".join(other))
    if shallow:
        out.append("- Warning: shallow git clone, this list may be incomplete.")
    return out or ["- No trading days so far this week."]


def build(root, week: str, now: datetime, ref: str = "HEAD") -> str:
    root = Path(root)
    mon_fri = calibration._week_days(week)
    days = [mon_fri[0], min(mon_fri[0] + timedelta(days=6), now.date())]
    if days[1] < days[0]:
        raise ValueError(f"{week} has not started yet")
    closes = evaluate.closes_from_ticks(evaluate.load_ticks(root))
    closes = {d: c for d, c in closes.items() if d <= days[1]}
    lines = [f"# Weekly scorecard {week.upper()} ({mon_fri[0]:%d %b} to {mon_fri[-1]:%d %b})",
             "Paper trading only, no real money.", "",
             "## Account vs buy-and-hold GOLDBEES", *account_lines(root, days, closes), "",
             "## Watch-only AI vs the v2 rule (weights GOLD/SILVER/COPPER %)", *proposal_lines(root, days, closes),
             twin_line(root, days[1]), "",
             "## Routines seen in git commits (a run that committed nothing is not seen)",
             *routine_lines(root, ref, mon_fri, now.date())]
    return "\n".join(lines) + "\n"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--root", default=str(ROOT))
    ap.add_argument("--week", help="ISO week such as 2026-W52 (default: the current IST week)")
    ap.add_argument("--ref", default="HEAD", help="git ref whose commit subjects list the routine runs")
    ap.add_argument("--now", help="ISO timestamp (testing)")
    a = ap.parse_args(argv)
    utf8_stdout()
    try:
        now = parse_now(a.now)
        sys.stdout.write(build(a.root, a.week or _week_of(now.date()), now, a.ref))
    except ValueError as e:
        print(str(e), file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
