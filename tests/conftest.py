"""Test configuration.

config/params.yaml ships with `strategy.mode: v2_trend` (the growth strategy). The older test files exercise the v1 Green
Guard rules (floor, sizing, score entries, month-end), which are intentionally unchanged under `mode: v1_scores`. So the
cached params every test module gets from config.load_params() are switched to v1_scores here, once, before any test
module is imported. v2 tests build their own copy with `v2_params()` (tests/test_trend.py, tests/test_engine_v2.py); a
test that reads the shipped YAML file directly checks that the shipped mode really is v2_trend.
"""
from __future__ import annotations

import copy

import pytest

from simgold import config

config.load_params()["strategy"]["mode"] = "v1_scores"
# The shipped file has `capital.idle: cash` (owner decision 2026-10-22). The older tests exercise the LIQUIDBEES path (the
# one-line rollback `capital.idle: liquidbees`), so the cached params keep that; cash mode has its own tests (tests/test_idle_cash.py).
config.load_params()["capital"]["idle"] = "liquidbees"
# The shipped email style is `report.portfolio_style: DAILY` (tests/test_daily_view.py); COMPACT is its one-line rollback (tests/test_email_compact.py). The older report tests exercise the previous
# email (the one-line rollback `AB`), so the cached params keep that; the compact tests switch it back on for themselves.
config.load_params()["report"]["portfolio_style"] = "AB"


def d5_params() -> dict:
    """A deep copy of the shipped params with the v2 trend core on: the D5 "stay invested" profile (50% gold floor, stop to gold)."""
    p = copy.deepcopy(config.load_params())
    p["strategy"]["mode"] = "v2_trend"
    return p


def v2_params() -> dict:
    """The plain v2 trend core (the numbers of the original PR): D5's floor, stop-to-gold and RSI-free entries switched off, so
    the tests of the trend rules themselves keep their meaning. D5 has its own tests (tests/test_d5.py)."""
    p = d5_params()
    st = p["strategy"]
    st["min_invested"], st["stop_to_gold"], st["entry"]["rsi_timing"] = 0.0, False, True
    return p


def cash_params(base: dict | None = None) -> dict:
    """A deep copy of the params with idle money as plain cash (the shipped setting)."""
    p = copy.deepcopy(base or config.load_params())
    p["capital"]["idle"] = "cash"
    return p


def pytest_configure(config):
    # tests/evals_ai: Layer 1 of the AI evals (deterministic guardrail evals of the routines' outputs; docs/AI_EVALS.md)
    config.addinivalue_line("markers", "ai_guardrail: deterministic guardrail evals of the AI routines' outputs (Layer 1)")


@pytest.fixture(autouse=True)
def _no_network_for_weekly_line(monkeypatch):
    """The weekly 'rules vs live' line downloads daily bars; tests never touch the network (it is simply left out)."""
    from simgold import weekly

    def _offline(p, start):
        raise RuntimeError("network disabled in tests")
    monkeypatch.setattr(weekly, "fetch_frames", _offline)


@pytest.fixture(autouse=True)
def _no_session_safe_mode_leak():
    """run_live.py --safe-mode is process-local (simgold.alerts.set_session_safe_mode); never let it leak between tests."""
    from simgold import alerts
    alerts.set_session_safe_mode(None)
    yield
    alerts.set_session_safe_mode(None)
