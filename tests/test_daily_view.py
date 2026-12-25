"""The Daily view (report.portfolio_style: DAILY, simgold/daily.py): the daily email and the dashboard's top section."""
import copy
import json
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import morning_email as ME  # noqa: E402

from simgold import config, daily, report  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
D = "2026-12-24"
HELD = [{"symbol": "GOLDBEES", "units": 437, "invested": 49406.36, "value": 44940.45}]
PRICES = {"GOLDBEES": 102.89, "SILVERBEES": 141.10, "HINDCOPPER": 377.95}


def params(mode="v3_alloc", morning=True):
    p = copy.deepcopy(config.load_params())
    p["strategy"]["mode"], p["allocation"]["phase"], p["report"]["morning_email"] = mode, "shadow", morning
    return p


def days_rows():
    return [{"date": d, "close_value": v, "prices": {"GOLDBEES": {"close": g}}}
            for d, v, g in (("2026-10-21", 100048.28, 118.13), ("2026-10-30", 98981.0, 115.0), ("2026-12-23", 93990.63, 101.69))]


def model(root, total=94514.76, p=None, **kw):
    a = dict(total=total, prev_total=93990.63, prev_date="2026-12-23", holdings=HELD, prices=PRICES, cash=49574.31, trades=[],
             targets=[{"symbol": "GOLDBEES", "state": "OFF"}], days=days_rows(), params=p or params())
    a.update(kw)
    return daily.build(D, root, **a)


def put(root, rel, data):
    f = root / rel
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")


@pytest.fixture
def root(tmp_path):
    put(tmp_path, f"logs/ticks-{D}.csv", "time,value\n09:16,1\n15:29,1\n")
    put(tmp_path, "memory/ltm/regime.json", {"metals": {"GOLD": {"label": "DOWN", "since": "2026-11-18"}}})
    return tmp_path


def test_money_lines_add_up_to_the_account_value(root):
    m = model(root)
    worth = sum(r.get("worth", 0) for r in m["money"])
    assert worth + m["cash"] == m["total"] == 94515
    gold, silver = m["money"][0], m["money"][1]
    assert gold["worth"] - gold["put"] == gold["gain"] and gold["gain_text"] == "↓ Loss ₹4,466"
    assert gold["line"] == "437 units, now ₹102.89 each" and silver["right"] == "Nothing invested"
    assert m["price_time"] == "Prices at 24 Dec, 15:29" and m["headline"] == "Below your start of ₹1,00,000"


def test_nothing_to_do_is_said_plainly(root):
    m = model(root)
    assert m["todo_title"] == "No, nothing to do" and m["todos"] == []
    assert m["health"] == "Trading works. No failing jobs found."
    assert "No, nothing to do" in daily.email_html(m) and "No, nothing to do" in daily.email_text(m)


def test_missing_tick_file_is_not_called_working(tmp_path):
    assert "Trading works" not in model(tmp_path)["health"]


def test_points_and_todos_come_from_health_signals(root):
    put(root, "state/alerts.json", {"alerts": {
        "a": {"status": "open", "severity": "medium", "step": "holiday_calendar_missing", "detail": "no NSE holiday list for 2027"},
        "b": {"status": "resolved", "severity": "high", "step": "ticks_stale"},
        "c": {"status": "open", "severity": "low", "step": "price-gap"}}})
    put(root, "memory/ltm/calibration.json", {"sets": [{"d": f"2026-12-{d}", "ph": "p"} for d in (22, 23, 24)]})
    for d in ("2026-12-23", D):
        daily.record_morning(root, d, False)
    m = model(root)
    assert [t["key"] for t in m["todos"]] == ["ai", "mail", "holidays"] and m["todo_title"] == "Yes, 3 things"
    assert m["health"] == "Trading works, but 2 helper jobs are failing."
    assert [p["key"] for p in m["points"]] == ["trend", "ai", "mail"]
    daily.record_morning(root, D, True)
    put(root, "memory/ltm/calibration.json", {"sets": [{"d": D, "ph": "f"}]})
    assert [t["key"] for t in model(root)["todos"]] == ["holidays"]


def test_trading_problem_wins_the_health_line(root):
    put(root, "state/safe_mode.json", {"on": True, "reason": "x"})
    m = model(root)
    assert m["health"].startswith("Trading needs attention") and m["points"][0]["key"] == "safe"


def test_green_only_above_the_start(root):
    for total in (94514.76, 100500.0):
        text = daily.email_html(model(root, total=total))
        assert not re.search(r"\bgreen\b", text, re.I)
    assert model(root, total=100500.0)["headline"] == "Above your start of ₹1,00,000"
    day = {"date": D, "portfolio": {"day_pnl": 524.0, "close": 94515.0}}
    assert report.subject_line(day).startswith("Metals Daybook · ") and report.subject_line(day).endswith("(up)")
    day["portfolio"]["close"] = 100500.0
    assert report.subject_line(day).endswith("(green)")


def test_gold_comparison_starts_both_lines_together(root):
    c = model(root)["compare"]
    assert c["since"] == "2026-10-21" and c["rows"][0][1] == c["rows"][0][2]
    assert c["gold"] == round(100048.28 * 102.89 / 118.13, 2) and c["title"] == "You lost less than holding only gold"


def test_email_is_gmail_safe_and_links_exist(root):
    m = model(root)
    html = daily.email_html(m, "https://claude.ai/artifact/x#2026-12-24")
    assert "Read more &rarr;" in html and not re.search(r"<(img|svg|script|style)\b|position:", html)
    for d in m["details"].values():
        for _, path in d["sources"]:
            assert path.startswith("reports/daily/") or (ROOT / path).exists() or path.startswith("memory/ltm/"), path


def test_render_email_uses_daily_and_falls_back_for_rollback(root):
    m = model(root)
    day = {"date": D, "daily": m, "money_summary": {"funds": {"style": "DAILY"}}, "portfolio": {}}
    assert report._is_daily(day)
    day["money_summary"]["funds"]["style"] = "COMPACT"
    assert not report._is_daily(day)
    day["money_summary"]["funds"]["style"], day["kind"] = "DAILY", "morning"
    assert not report._is_daily(day)


def test_failed_morning_send_is_recorded(root):
    ME.record(root, "2026-12-07", False)
    ME.record(root, "2026-12-08", False)
    d = json.loads((root / daily.MORNING_HEALTH).read_text(encoding="utf-8"))
    assert d["failing_since"] == "2026-12-07" and len(d["failed_days"]) == 2


def test_dashboard_template_draws_the_daily_view():
    page = (ROOT / "docs" / "dashboard" / "template.html").read_text(encoding="utf-8")
    for bit in ('id="daily"', "Do you need to do anything?", "What you should know", "Read more", "Nothing invested", "daily: r.daily"):
        assert bit in page


def evening(root, style="DAILY", close=94515.0):
    return {"date": D, "daily": model(root), "money_summary": {"funds": {"style": style}},
            "portfolio": {"day_pnl": 524.0, "close": close}}


def test_daily_emails_keep_the_inbox_accept_reject_link(root):
    url = "https://claude.ai/artifact/inbox1"
    want = f"{url}#daily-{D}"
    day = evening(root)
    html, text = report.render_email(day, inbox_url=url), report.render_text(day, inbox_url=url)
    assert f'href="{want}"' in html and report.INBOX_LABEL in html
    assert f"{report.INBOX_LABEL}: {want}" in text
    for out in (report.render_email(day), report.render_text(day)):      # no inbox URL configured: no link, as before
        assert report.INBOX_LABEL not in out


def test_backup_email_path_carries_the_inbox_link(root, tmp_path):
    url = "https://claude.ai/artifact/inbox1"
    paths = report.write_reports(evening(root), tmp_path / "out", D, ROOT / "templates" / "daily_report_template.html", inbox_url=url)
    for k in ("email", "txt"):
        assert f"{url}#daily-{D}" in paths[k].read_text(encoding="utf-8")


def test_no_card_row_and_its_facts_are_in_your_money(root):
    m = model(root)
    html, text = daily.email_html(m), daily.email_text(m)
    gold, silver = m["money"][0], m["money"][1]
    assert gold["extra"] == "Up 1.2% today · 48% of your money" and silver["extra"] == "No price change known"
    assert html.count(">Gold</b>") == 1 and 'width="33%"' not in html
    assert gold["extra"] in html and gold["extra"] in text
    page = (ROOT / "docs" / "dashboard" / "template.html").read_text(encoding="utf-8")
    assert "dv-metals" not in page and "% of your money" in page and "% today" in page


def test_compact_rollback_restores_the_old_subject(root):
    head = "Metals Daybook · 📈 Thu 24 Dec · +₹524 "
    assert report.subject_line(evening(root)) == head + "(up)"
    for style in ("COMPACT", "AB"):
        assert report.subject_line(evening(root, style)) == head + "(green)"
