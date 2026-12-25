#!/usr/bin/env python3
"""Silent-failure alerts: one GitHub issue per problem, closed when healthy (paper trading only). No AI, no email, no trading.

  python tools/failure_alerts.py [--root DIR] [--now ISO] [--dry-run]

Each check looks at the latest trading day whose deadline has passed and answers bad / healthy / unknown (unknown = the
state no longer describes that day: the issue is left as it is).
  morning_email  after 11:00 IST: state/morning_sent.json does not say "sent" (switch report.morning_email on)
  backup_email   an hour after report.backup_after: a report-retry run failed that day and the report is still not delivered
  allocation     after 15:30 IST: state/allocation.json has no final by the allocation routine (strategy.mode v3_alloc)
  daily_report   after 21:00 IST: neither reports/daily/D.sent.json nor a backup_sent status
One open issue per title (found by title, so a missing or dropped label makes no duplicate; the label is created or put
back). Each further failing day adds one comment (GitHub notifies) and updates the body. The issue closes, with a comment,
when the latest due day passes the check or the check is switched off; "unknown" never closes it. A problem closed by hand
is not reopened for the same day. The repository is public: issue text is fixed sentences plus the day, never file
contents. Exit 1 when GitHub could not be read or written.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
from pathlib import Path

from _common import ROOT, parse_now, utf8_stdout

from fallback_report import real_gh
from simgold import config
from simgold.market import is_trading_day

LABEL = "failure-alert"
BOT = "github-actions[bot]"
TITLES = {
    "morning_email": "Metals Daybook alert: morning email not sent",
    "backup_email": "Metals Daybook alert: backup email workflow failed",
    "allocation": "Metals Daybook alert: no allocation final",
    "daily_report": "Metals Daybook alert: daily report not sent",
}


def due_day(now: dt.datetime, deadline: dt.time) -> dt.date:
    """Latest trading day whose `deadline` (IST) is not in the future."""
    d = now.date() if now.time() >= deadline else now.date() - dt.timedelta(days=1)
    while not is_trading_day(d):
        d -= dt.timedelta(days=1)
    return d


def read_json(path: Path) -> dict:
    try:
        d = json.loads(path.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def delivered(root: Path, day: str) -> bool | None:
    """True: sent. False: not sent. None: the retry state has moved on, so a backup for `day` cannot be ruled out."""
    if (root / "reports" / "daily" / f"{day}.sent.json").is_file():
        return True
    s = read_json(root / "state" / "report_retry.json")
    if s.get("date") == day:
        return s.get("status") in ("backup_sent", "sent")
    return None if str(s.get("date", "")) > day else False


def check_morning(root: Path, day: str) -> bool | None:
    m = read_json(root / "state" / "morning_sent.json")
    if str(m.get("date", "")) > day:
        return None
    return m.get("date") == day and m.get("status", "sent") == "sent"


def check_allocation(root: Path, day: str) -> bool | None:
    a = read_json(root / "state" / "allocation.json")
    if str(a.get("for_date", "")) > day:
        return None
    return a.get("for_date") == day and a.get("phase") == "final" and a.get("by") == "allocation"


def check_backup(root: Path, day: str, repo: str, gh) -> bool | None:
    ok = delivered(root, day)
    if ok is not False:
        return ok
    out = json.loads(gh(["api", f"repos/{repo}/actions/workflows/report-retry.yml/runs?status=failure&created={day}&per_page=1"]))
    return not out["total_count"]


def checks(root: Path, now: dt.datetime, repo: str, gh) -> list[tuple[str, str, bool | None]]:
    """-> [(problem, day, healthy)]. A check that does not apply (switched off) is healthy."""
    params = config.load_params(root / "config" / "params.yaml")
    report = params.get("report") or {}
    h, m = map(int, str(report.get("backup_after") or "16:30").split(":"))
    out = []

    def add(key, deadline, fn, applies=True):
        day = due_day(now, deadline).isoformat()
        try:
            out.append((key, day, fn(day) if applies else True))
        except Exception as e:  # noqa: BLE001 - one unreadable check must not hide the others
            print(f"{key}: check failed ({type(e).__name__})")
            out.append((key, day, None))

    add("morning_email", dt.time(11, 0), lambda d: check_morning(root, d), bool(report.get("morning_email")))
    add("backup_email", dt.time(h + 1, m), lambda d: check_backup(root, d, repo, gh))
    add("allocation", dt.time(15, 30), lambda d: check_allocation(root, d),
        (params.get("strategy") or {}).get("mode") == "v3_alloc")
    add("daily_report", dt.time(21, 0), lambda d: delivered(root, d))
    return out


def marker(key: str, day: str) -> str:
    return f"<!-- {LABEL}:{key}:{day} -->"


WHAT = {
    "morning_email": "state/morning_sent.json does not say the morning email was sent. Check the morning-email workflow "
                     "(a send whose marker push failed also shows here).",
    "backup_email": "A report-retry run failed and no report or backup email is recorded. Check the report-retry workflow.",
    "allocation": "state/allocation.json has no final written by the allocation routine. Check the 14:40 routine.",
    "daily_report": "Neither the daily report nor the backup email is recorded as sent. Check the daily_report routine "
                    "and the report-retry workflow.",
}


def body_for(key: str, day: str, repo: str) -> str:
    return (f"Trading day **{day}**: {WHAT[key]}\n\nRuns: https://github.com/{repo}/actions\n\n"
            "Each further failing day adds a comment. This issue closes itself when the latest trading day passes the "
            f"check (or the check is switched off). Paper trading only.\n\n{marker(key, day)}")


def trusted(item: dict) -> bool:
    """Written by this tool or a maintainer: anyone can open an issue or comment on a public repository."""
    return ((item.get("user") or {}).get("login") == BOT
            or item.get("author_association") in ("OWNER", "MEMBER", "COLLABORATOR"))


def labelled(issue: dict) -> bool:
    return any(x.get("name") == LABEL for x in issue.get("labels") or [])


def list_issues(repo: str, gh) -> list[dict]:
    """All open issues and the 100 most recently updated closed ones, not filtered by label."""
    out, page = [], 1
    while True:
        batch = json.loads(gh(["api", f"repos/{repo}/issues?state=open&per_page=100&page={page}"]))
        out += batch
        if len(batch) < 100:
            break
        page += 1
    return out + json.loads(gh(["api", f"repos/{repo}/issues?state=closed&sort=updated&direction=desc&per_page=100"]))


def ensure_label(repo: str, gh) -> None:
    try:
        gh(["api", "-X", "POST", f"repos/{repo}/labels", "-f", f"name={LABEL}", "-f", "color=d73a4a"])
    except Exception:  # noqa: BLE001 - it already exists; a real GitHub fault shows on the next call
        pass


def sync(results, repo: str, gh, dry_run: bool = False) -> list[str]:
    """Open, update or close the one issue of each problem."""
    listed = list_issues(repo, gh)
    said = []
    for key, day, healthy in results:
        if healthy is None:
            said.append(f"{key} {day}: unknown, left as it is")
            continue
        # a label can only be set by a maintainer, so it vouches for an issue as much as the author does
        mine = [i for i in listed if i.get("title") == TITLES[key] and "pull_request" not in i
                and (labelled(i) or trusted(i))]
        openi = sorted((i for i in mine if i.get("state") == "open"), key=lambda i: i["number"])
        path = f"repos/{repo}/issues"
        actions = []          # (words, gh args)
        keep = [] if healthy else openi[:1]
        for i in openi[len(keep):]:          # healthy: all of them; otherwise duplicates
            n = i["number"]
            note = f"Healthy again ({day}). Closing." if healthy else f"Duplicate of #{openi[0]['number']}. Closing."
            actions.append((f"comment #{n}", ["api", "-X", "POST", f"{path}/{n}/comments", "-f", f"body={note}"]))
            actions.append((f"close #{n}", ["api", "-X", "PATCH", f"{path}/{n}", "-f", "state=closed"]))
        if not healthy:
            mark, body = marker(key, day), body_for(key, day, repo)
            if keep:
                n = keep[0]["number"]
                if not labelled(keep[0]):
                    actions.append((f"label #{n}", ["api", "-X", "POST", f"{path}/{n}/labels", "-f", f"labels[]={LABEL}"]))
                if mark not in (keep[0].get("body") or ""):
                    # comment first, body second: if the body write fails, the next run sees the comment and does not repeat it
                    seen = json.loads(gh(["api", f"{path}/{n}/comments?since={day}T00:00:00Z&per_page=100"]))
                    if not any(mark in (c.get("body") or "") and trusted(c) for c in seen):
                        note = f"Failing again on trading day **{day}**: {WHAT[key]}\n\n{mark}"
                        actions.append((f"comment #{n}", ["api", "-X", "POST", f"{path}/{n}/comments", "-f", f"body={note}"]))
                    actions.append((f"update #{n}", ["api", "-X", "PATCH", f"{path}/{n}", "-f", f"body={body}"]))
            elif not any(mark in (i.get("body") or "") for i in mine):
                actions.append(("open", ["api", "-X", "POST", path, "-f", f"title={TITLES[key]}", "-f", f"body={body}",
                                         "-f", f"labels[]={LABEL}"]))
        if not dry_run:
            if any(words == "open" or words.startswith("label") for words, _ in actions):
                ensure_label(repo, gh)
            for _, args in actions:
                gh(args)
        said.append(f"{key} {day}: {'healthy' if healthy else 'PROBLEM'}"
                    + (f" ({', '.join(w for w, _ in actions)})" if actions else ""))
    return said


def main(argv=None, gh=real_gh) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--root", default=str(ROOT))
    ap.add_argument("--now")
    ap.add_argument("--dry-run", action="store_true", help="read GitHub, write nothing")
    a = ap.parse_args(argv)
    utf8_stdout()
    repo = os.environ.get("GITHUB_REPOSITORY", "Rammanobi/simulate_gold")
    try:
        print("\n".join(sync(checks(Path(a.root), parse_now(a.now), repo, gh), repo, gh, a.dry_run)))
    except Exception as e:  # noqa: BLE001 - a red step is the signal; never print the response
        print(f"failure alerts could not talk to GitHub: {type(e).__name__}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
