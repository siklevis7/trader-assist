from dataclasses import replace
from datetime import datetime, timezone

import numpy as np
import pandas as pd

from conftest import EURUSD, XAUUSD, lpl_from
from traderassist.models import AccountKind, Direction, Position, Quote
from traderassist.risk import (RiskState, correlation_conflict, floor_to_step, plan_order,
                               position_risk, size_position)


def test_floor_to_step_never_rounds_up():
    assert floor_to_step(0.129, 0.01) == 0.12
    assert floor_to_step(0.1299999, 0.01) == 0.12
    assert floor_to_step(0.13, 0.01) == 0.13     # exact values survive float noise
    assert floor_to_step(1.7, 0.1) == 1.7
    assert floor_to_step(3.9, 1) == 3


def test_size_position_risk_never_exceeded():
    # 200-point stop on EURUSD = $200 per lot; $100 risk -> 0.50 lots
    lots = size_position(100.0, 200.0, EURUSD)
    assert lots == 0.5
    rng = np.random.default_rng(1)
    for _ in range(2000):
        risk = float(rng.uniform(1, 1000))
        lpl = float(rng.uniform(1, 5000))
        lots = size_position(risk, lpl, EURUSD)
        assert lots * lpl <= risk + 1e-9


def test_size_position_below_minimum_returns_zero():
    assert size_position(1.0, 500.0, EURUSD) == 0.0   # would need 0.002 lots


def test_size_position_capped_at_max():
    assert size_position(1e9, 1.0, EURUSD) == EURUSD.volume_max


def test_plan_order_ok(settings, account, buy_setup, quote):
    state = RiskState(day_start_balance=10_000)
    plan, chk = plan_order(buy_setup, quote, EURUSD, account, settings, state, lpl_from(EURUSD))
    assert chk.ok, chk.reasons
    assert plan.entry == quote.ask
    assert plan.risk_money <= account.balance * settings.risk_pct_demo / 100 + 1e-9
    assert plan.volume == 0.49   # $100 / (201 points * $1) = 0.4975 -> floored


def test_plan_order_rejects_stop_on_wrong_side(settings, account, buy_setup):
    q = Quote("EURUSD", bid=1.09700, ask=1.09702, time=datetime.now(timezone.utc))
    plan, chk = plan_order(buy_setup, q, EURUSD, account, settings,
                           RiskState(day_start_balance=10_000), lpl_from(EURUSD))
    assert plan is None and not chk.ok


def test_plan_order_rejects_when_price_drifted(settings, account, buy_setup):
    q = Quote("EURUSD", bid=1.10150, ask=1.10152, time=datetime.now(timezone.utc))
    plan, chk = plan_order(buy_setup, q, EURUSD, account, settings,
                           RiskState(day_start_balance=10_000), lpl_from(EURUSD))
    assert plan is None
    assert any("expired" in m for m in chk.reasons)


def test_target_keeps_rr_from_actual_entry(settings, account, buy_setup, quote):
    plan, chk = plan_order(buy_setup, quote, EURUSD, account, settings,
                           RiskState(day_start_balance=10_000), lpl_from(EURUSD))
    assert chk.ok
    rr = (plan.target - plan.entry) / (plan.entry - plan.stop)
    assert abs(rr - buy_setup.rr) < 0.01


def test_plan_order_rejects_wide_spread(settings, account, buy_setup):
    q = Quote("EURUSD", bid=1.09970, ask=1.10030, time=datetime.now(timezone.utc))
    plan, chk = plan_order(buy_setup, q, EURUSD, account, settings,
                           RiskState(day_start_balance=10_000), lpl_from(EURUSD))
    assert plan is None
    assert any("Spread" in m for m in chk.reasons)


def test_daily_loss_limit_blocks(settings, account, buy_setup, quote):
    state = RiskState(day_start_balance=10_000, realized_today=-300)
    plan, chk = plan_order(buy_setup, quote, EURUSD, account, settings, state, lpl_from(EURUSD))
    assert plan is None
    assert any("Daily loss limit" in m for m in chk.reasons)


def test_floating_loss_counts_toward_daily_limit(settings, account, buy_setup, quote):
    acct = replace(account, equity=account.balance - 250)
    state = RiskState(day_start_balance=10_000, realized_today=-60)
    plan, _ = plan_order(buy_setup, quote, EURUSD, acct, settings, state, lpl_from(EURUSD))
    assert plan is None


def test_losing_streak_halves_risk(settings, account, buy_setup, quote):
    state = RiskState(day_start_balance=10_000, consecutive_losses=3)
    plan, chk = plan_order(buy_setup, quote, EURUSD, account, settings, state, lpl_from(EURUSD))
    assert chk.ok
    assert plan.risk_money <= 50.0 + 1e-9


def test_live_uses_lower_risk(settings, account, buy_setup, quote):
    live = replace(account, kind=AccountKind.LIVE)
    plan, _ = plan_order(buy_setup, quote, EURUSD, live, settings,
                         RiskState(day_start_balance=10_000), lpl_from(EURUSD))
    assert plan.risk_money <= 50.0 + 1e-9


def test_open_risk_cap(settings, account, buy_setup, quote):
    state = RiskState(day_start_balance=10_000, open_risk_money=200.0)
    plan, chk = plan_order(buy_setup, quote, EURUSD, account, settings, state, lpl_from(EURUSD))
    assert plan is None and any("open risk" in m for m in chk.reasons)


def test_account_too_small(settings, buy_setup, quote, account):
    tiny = replace(account, balance=50.0, equity=50.0, margin_free=50.0)
    plan, chk = plan_order(buy_setup, quote, EURUSD, tiny, settings,
                           RiskState(day_start_balance=50), lpl_from(EURUSD))
    assert plan is None and any("too small" in m for m in chk.reasons)


def test_margin_check(settings, account, buy_setup, quote):
    plan, chk = plan_order(buy_setup, quote, EURUSD, account, settings,
                           RiskState(day_start_balance=10_000), lpl_from(EURUSD),
                           margin_fn=lambda *a: 50_000.0)
    assert plan is None and any("margin" in m for m in chk.reasons)


def test_correlation_conflict():
    rng = np.random.default_rng(0)
    base = rng.normal(0, 1, 300)
    rets = pd.DataFrame({"EURUSD": base, "GBPUSD": base + rng.normal(0, 0.2, 300),
                         "USDJPY": -base + rng.normal(0, 0.2, 300)})
    open_pos = [Position(1, "EURUSD", Direction.BUY, 0.1, 1.1, 1.09, 1.12,
                         datetime.now(timezone.utc))]
    assert correlation_conflict("GBPUSD", Direction.BUY, open_pos, rets, 0.75)
    assert correlation_conflict("GBPUSD", Direction.SELL, open_pos, rets, 0.75) is None
    assert correlation_conflict("USDJPY", Direction.SELL, open_pos, rets, 0.75)


def test_position_risk_zero_after_breakeven():
    lpl = lpl_from(XAUUSD)
    p = Position(1, "XAUUSD", Direction.BUY, 0.10, 2000.0, 1990.0, 2030.0, datetime.now(timezone.utc))
    assert abs(position_risk(p, lpl) - 100.0) < 1e-6
    p.sl = 2000.0
    assert position_risk(p, lpl) == 0.0
