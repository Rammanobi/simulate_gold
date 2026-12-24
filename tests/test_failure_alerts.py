"""tools/failure_alerts.py (fake GitHub, fake clock, no network)."""
from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import failure_alerts as F  # noqa: E402
from simgold.market import IST  # noqa: E402

D = "2026-10-14"      # a Wednesday, trading day


class GH:
    def __init__(self, failed_runs=0):
        self.issues, self.writes, self.failed_runs = [], 0, failed_runs

    def __call__(self, args, stdin=None):
        fields = dict(x.split("=", 1) for x in args if "=" in x and not x.startswith("repos/"))
        path = next(x for x in args if x.startswith("repos/"))
        if "-X" not in args:
            return json.dumps({"total_count": self.failed_runs} if "/runs?" in path else self.issues)
        self.writes += 1
        if args[2] == "POST" and path.endswith("/issues"):
            self.issues.append({"number": len(self.issues) + 1, "state": "open", "title": fields["title"], "body": fields["body"]})
        elif args[2] == "PATCH":
            self.issues[int(path.rsplit("/", 1)[1]) - 1].update(fields)
        return "{}"

    def open(self):
        return [i["title"] for i in self.issues if i["state"] == "open"]


@pytest.fixture
def root(tmp_path):
    for d in ("config", "state", "reports/daily"):
        (tmp_path / d).mkdir(parents=True)
    (tmp_path / "config" / "params.yaml").write_text(
        (ROOT / "config" / "params.yaml").read_text(encoding="utf-8"), encoding="utf-8")
    return tmp_path


def put(root, name, **data):
    (root / name).write_text(json.dumps(data), encoding="utf-8")


def healthy(root, day=D):
    put(root, "state/morning_sent.json", date=day, status="sent")
    put(root, "state/allocation.json", for_date=day, phase="final", by="allocation")
    put(root, f"reports/daily/{day}.sent.json")


def go(root, gh, hhmm="22:00", day=D):
    now = datetime.fromisoformat(f"{day}T{hhmm}").replace(tzinfo=IST)
    F.sync(F.checks(root, now, "o/r", gh), "o/r", gh)


def test_healthy_day_opens_nothing(root):
    healthy(root)
    gh = GH()
    go(root, gh)
    assert gh.writes == 0


def test_each_problem_one_issue_no_duplicates_then_closed(root):
    gh = GH(failed_runs=1)
    go(root, gh)
    assert sorted(gh.open()) == sorted(F.TITLES.values())
    n = gh.writes
    go(root, gh)
    assert gh.writes == n and len(gh.issues) == 4
    healthy(root)
    go(root, gh)
    assert gh.open() == []


def test_next_day_updates_the_same_issue(root):
    gh = GH()
    go(root, gh)
    n = len(gh.issues)
    go(root, gh, day="2026-10-15")
    assert len(gh.issues) == n and all("2026-10-15" in i["body"] for i in gh.issues)


def test_closed_by_hand_is_not_reopened_for_the_same_day(root):
    gh = GH()
    go(root, gh)
    for i in gh.issues:
        i["state"] = "closed"
    go(root, gh)
    assert gh.open() == []
    go(root, gh, day="2026-10-15")
    assert gh.open()


def test_duplicates_are_closed(root):
    gh = GH()
    go(root, gh)
    gh.issues.append(dict(gh.issues[0], number=len(gh.issues) + 1))
    go(root, gh)
    assert len(gh.open()) == len(set(gh.open()))


def test_deadlines_and_non_trading_days():
    def due(s, h):
        return F.due_day(datetime.fromisoformat(s), datetime.strptime(h, "%H:%M").time()).isoformat()
    assert due(f"{D}T15:29", "15:30") == "2026-10-13"
    assert due(f"{D}T15:30", "15:30") == D
    assert due("2026-10-18T12:00", "15:30") == "2026-10-16"       # Sunday -> Friday


def test_state_that_moved_on_is_unknown(root):
    put(root, "state/morning_sent.json", date="2026-10-15", status="sent")
    put(root, "state/allocation.json", for_date="2026-10-15", phase="provisional", by="premarket")
    put(root, "state/report_retry.json", date="2026-10-15", status="attempt 1 of 8")
    assert F.check_morning(root, D) is None
    assert F.check_allocation(root, D) is None
    assert F.delivered(root, D) is None


def test_claims_provisional_and_fastlane_do_not_count(root):
    put(root, "state/morning_sent.json", date=D, status="claimed")
    assert F.check_morning(root, D) is False
    for phase, by in (("provisional", "premarket"), ("final", "fastlane")):
        put(root, "state/allocation.json", for_date=D, phase=phase, by=by)
        assert F.check_allocation(root, D) is False


def test_backup_needs_a_failed_run_and_backup_sent_is_delivered(root):
    assert F.check_backup(root, D, "o/r", GH()) is True
    assert F.check_backup(root, D, "o/r", GH(failed_runs=1)) is False
    put(root, "state/report_retry.json", date=D, status="backup_sent")
    assert F.check_backup(root, D, "o/r", GH(failed_runs=1)) is True and F.delivered(root, D) is True


def test_github_error_exits_1_and_writes_nothing(root, capsys):
    def broken(args, stdin=None):
        raise RuntimeError("secret response")
    assert F.main(["--root", str(root), "--now", f"{D}T22:00"], gh=broken) == 1
    assert "secret response" not in capsys.readouterr().out
