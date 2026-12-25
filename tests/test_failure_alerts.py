"""tools/failure_alerts.py (fake GitHub, fake clock, no network)."""
from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import failure_alerts as F  # noqa: E402
from simgold.market import IST  # noqa: E402

D = "2026-10-14"      # a Wednesday, trading day


class GH:
    """In-memory issues, comments and labels."""

    def __init__(self, failed_runs=0):
        self.issues, self.comments, self.labels, self.writes, self.failed_runs = [], {}, set(), 0, failed_runs
        self.sent = []

    def __call__(self, args, stdin=None):
        fields = dict(x.split("=", 1) for x in args if "=" in x and not x.startswith("repos/"))
        path = next(x for x in args if x.startswith("repos/"))
        bot = {"login": F.BOT}
        if "-X" not in args:
            if "/runs?" in path:
                return json.dumps({"total_count": self.failed_runs})
            if "/comments?" in path:
                return json.dumps(self.comments.get(int(path.split("/")[4]), []))
            state = "open" if "state=open" in path else "closed"
            found = [i for i in self.issues if i["state"] == state]
            page = int(path.split("page=")[-1]) if "&page=" in path else 1
            return json.dumps(found[(page - 1) * 100:page * 100])
        self.writes += 1
        self.sent.append(args)
        if path.endswith("/labels") and "/issues/" not in path:
            if fields["name"] in self.labels:
                raise RuntimeError("422")
            self.labels.add(fields["name"])
            return "{}"
        if args[2] == "POST" and path.endswith("/issues"):
            self.add(fields["title"], fields["body"], labels=[{"name": fields["labels[]"]}], user=bot)
            return "{}"
        n = int(path.split("/")[4])
        if path.endswith("/comments"):
            self.comments.setdefault(n, []).append({"body": fields["body"], "user": bot})
        elif path.endswith("/labels"):
            self.issues[n - 1]["labels"].append({"name": fields["labels[]"]})
        else:
            self.issues[n - 1].update(fields)
        return "{}"

    def add(self, title, body="", state="open", **more):
        self.issues.append({"number": len(self.issues) + 1, "state": state, "title": title, "body": body,
                            "labels": [], **more})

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


def test_each_new_failing_day_adds_exactly_one_comment(root):
    gh = GH()
    go(root, gh)
    assert gh.comments == {}
    for day in ("2026-10-15", "2026-10-15", "2026-10-16"):
        go(root, gh, day=day)
    for n in gh.comments:
        assert [c["body"].count("Failing again") for c in gh.comments[n]] == [1, 1]
    assert len(gh.comments) == len(gh.issues)


def test_comment_is_not_repeated_when_the_body_update_failed(root):
    gh = GH()
    go(root, gh)
    old = [i["body"] for i in gh.issues]
    go(root, gh, day="2026-10-15")
    for i, body in zip(gh.issues, old):
        i["body"] = body
    go(root, gh, day="2026-10-15")
    assert all(len(c) == 1 for c in gh.comments.values())


def test_closes_with_a_comment_on_a_later_healthy_day_and_when_switched_off(root):
    gh = GH()
    go(root, gh)
    healthy(root, "2026-10-15")
    go(root, gh, day="2026-10-15")
    assert gh.open() == []
    assert all("Healthy again" in c[-1]["body"] for c in gh.comments.values())
    gh2 = GH()
    put(root, "state/allocation.json", for_date="2026-10-16", phase="provisional", by="premarket")
    go(root, gh2, day="2026-10-16")
    assert F.TITLES["allocation"] in gh2.open()
    off = root / "off"                        # params are cached per path, so a new root
    for d in ("config", "state", "reports/daily"):
        (off / d).mkdir(parents=True)
    (off / "config" / "params.yaml").write_text(
        (root / "config" / "params.yaml").read_text(encoding="utf-8").replace("mode: v3_alloc", "mode: v2_trend"),
        encoding="utf-8")
    go(off, gh2, day="2026-10-16")
    assert F.TITLES["allocation"] not in gh2.open()


def test_label_is_created_and_a_dropped_label_makes_no_duplicate(root):
    gh = GH()
    go(root, gh)
    assert gh.labels == {F.LABEL}
    n = len(gh.issues)
    for i in gh.issues:
        i["labels"] = []
    gh.labels.clear()
    go(root, gh, day="2026-10-15")
    assert len(gh.issues) == n and gh.labels == {F.LABEL}
    assert all(F.labelled(i) for i in gh.issues)


def test_title_match_reads_past_the_first_page(root):
    gh = GH()
    for k in range(100):
        gh.add(f"other {k}")
    gh.add(F.TITLES["daily_report"], user={"login": F.BOT})
    go(root, gh)
    assert gh.open().count(F.TITLES["daily_report"]) == 1


def test_a_strangers_issue_with_the_same_title_is_ignored(root):
    gh = GH()
    gh.add(F.TITLES["daily_report"], F.marker("daily_report", D), user={"login": "x"}, author_association="NONE")
    go(root, gh)
    assert gh.open().count(F.TITLES["daily_report"]) == 2 and 1 not in gh.comments


def test_issue_text_never_carries_state_file_contents(root):
    secret = "someone@example.com ghp_SECRET"
    put(root, "state/morning_sent.json", date=D, status=secret, to=secret)
    put(root, "state/allocation.json", for_date=D, phase=secret, by=secret, note=secret)
    put(root, "state/report_retry.json", date=D, status=secret)
    gh = GH(failed_runs=1)
    go(root, gh)
    go(root, gh, day="2026-10-15")
    assert gh.sent and "SECRET" not in str(gh.sent) and "example.com" not in str(gh.sent)


def test_own_workflow_and_watchdog_without_the_job():
    wf = ROOT / ".github" / "workflows"
    doc = yaml.safe_load((wf / "failure-alerts.yml").read_text(encoding="utf-8"))
    assert doc["concurrency"] == {"group": "failure-alerts", "cancel-in-progress": False}
    assert doc["permissions"] == {"contents": "read", "issues": "write", "actions": "read"}
    assert "secrets." not in (wf / "failure-alerts.yml").read_text(encoding="utf-8")
    assert "failure" not in (wf / "watchdog.yml").read_text(encoding="utf-8").replace("status=failure", "")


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
    gh.issues.append(dict(gh.issues[0], number=len(gh.issues) + 1, labels=[]))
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
