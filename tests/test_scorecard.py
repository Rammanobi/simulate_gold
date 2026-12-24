"""tools/scorecard.py on a small fixture repo: account vs gold, watch-only proposals, routine commits."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import scorecard  # noqa: E402
from _common import parse_now  # noqa: E402

NOW = parse_now("2026-12-04T18:00:00+05:30")          # a Friday
V2 = {"GOLDBEES": 0.5, "SILVERBEES": 0.0, "HINDCOPPER": 0.0}


def _git(root, *args, date="2026-12-01T09:00:00+05:30"):
    env = dict(os.environ, GIT_AUTHOR_DATE=date, GIT_COMMITTER_DATE=date)
    subprocess.run(["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false",
                    *args], check=True, capture_output=True, env=env)


@pytest.fixture
def root(tmp_path):
    for d in ("state", "logs", "memory/ltm"):
        (tmp_path / d).mkdir(parents=True)
    (tmp_path / "state" / "equity.csv").write_text(
        "date,value\n2026-11-27,100000\n2026-12-01,101000\n2026-12-04,102000\n")
    for day, gold in (("2026-11-27", 100), ("2026-12-01", 100), ("2026-12-02", 110), ("2026-12-04", 101)):
        (tmp_path / "logs" / f"ticks-{day}.csv").write_text(f"time,GOLDBEES,SILVERBEES,HINDCOPPER\n15:30,{gold},50,200\n")
    for day in ("2026-12-01", "2026-12-02"):
        rec = {"action": "ALLOC", "alloc_mode": "shadow_v2_trades", "v2_targets": V2,
               "alloc": {"advice": "hold_default", "proposal": None}}
        (tmp_path / "logs" / f"decisions-{day}.jsonl").write_text(json.dumps(rec) + "\n")
    _git(tmp_path, "init", "-q")
    for msg, when in (("routine(premarket): 2026-12-01 provisional", "2026-12-01T08:51:00+05:30"),
                      ("routine(hourly): 12:16 budget THRIFT", "2026-12-02T06:46:00+00:00"),
                      ("routine(hourly): 14:20 bias", "2026-12-02T14:20:00+05:30"),
                      ("paper-trade: 15:30 IST", "2026-12-02T15:30:00+05:30"),
                      ("routine(weekly): 2026-W49 review", "2026-12-05T09:52:00+05:30")):
        _git(tmp_path, "commit", "-q", "--allow-empty", "-m", msg, date=when)
    return tmp_path


def _ledger(root, phase, weights):
    row = {"d": "2026-12-01", "ph": phase, "t": "2026-12-01T14:41:00", "c": 0.6, "w": weights, "dw": [1, 0, 0],
           "px": [100, 50, 200], "h": 5, "sc": [], "st": "o"}
    (root / "memory" / "ltm" / "calibration.json").write_text(json.dumps({"v": 1, "sets": [row]}))


def test_no_real_proposals(root):
    _ledger(root, "p", None)
    out = scorecard.build(root, "2026-W49", NOW)
    assert "0 of 2 this week, 0 of 2 since watch-only began (2026-12-01)" in out
    assert "No real proposals yet" in out
    assert "This week (2026-11-27 to 2026-12-04): account +2.00%" in out
    assert "GOLDBEES +1.00%; excess +1.00%" in out
    assert "Tue 01 Dec: premarket" in out and "Wed 02 Dec: hourly x2" in out
    assert "Thu 03 Dec: none committed" in out
    assert "weekly" not in out                      # Saturday is after --now
    assert "Shadow twins: no data." in out


def test_final_proposal_is_scored_on_the_next_day(root):
    _ledger(root, "f", [1.0, 0.0, 0.0])
    before = sorted((p, p.read_bytes()) for p in root.rglob("*") if p.is_file() and ".git" not in p.parts)
    out = scorecard.build(root, "2026-W49", NOW)
    assert "1 of 2 this week" in out
    assert "2026-12-01: AI 100/0/0 vs v2 50/0/0; next day (2026-12-02) AI +10.00%, v2 +5.00%" in out
    assert "AI minus v2, sum of one-day returns +5.00 points" in out
    assert before == sorted((p, p.read_bytes()) for p in root.rglob("*") if p.is_file() and ".git" not in p.parts)


def test_past_week_ignores_later_data_and_future_week_is_refused(root):
    _ledger(root, "f", [1.0, 0.0, 0.0])
    out = scorecard.build(root, "2026-W48", NOW)
    assert "0 of 0 this week, 0 of 0" in out and "No real proposals yet" in out
    assert scorecard.main(["--root", str(root), "--week", "2027-W01", "--now", NOW.isoformat()]) == 2
