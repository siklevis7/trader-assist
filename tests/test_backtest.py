from datetime import datetime, timezone

import numpy as np
import pandas as pd
import pytest

from conftest import EURUSD
from traderassist.backtest import (BTTrade, apply_portfolio, report, run_market, simulate_trade)
from traderassist.config import Settings
from traderassist.data import resample, synthetic_ohlc
from traderassist.learner import train
from traderassist.models import Direction, Setup


def _frame(bars):
    """bars: list of (open, high, low, close). Spread 0, ATR 0.001, no day end."""
    idx = pd.date_range("2026-01-05 08:00", periods=len(bars), freq="15min", tz="UTC")
    df = pd.DataFrame(bars, columns=["open", "high", "low", "close"], index=idx)
    df["spread"] = 0.0
    df["atr"] = 0.0010
    df["day_end"] = False
    return df


def _setup(direction=Direction.BUY, entry=1.1000, stop=1.0980, rr=2.0):
    risk = abs(entry - stop)
    return Setup("EURUSD", "trend_pullback", direction, entry, stop,
                 entry + direction.sign * rr * risk, datetime(2026, 1, 5, tzinfo=timezone.utc))


def _settings(**kw):
    s = Settings()
    s.partial_close_fraction = 0.5
    s.move_to_breakeven = True
    s.trailing_stop = False   # disable trailing unless a test wants it
    for k, v in kw.items():
        setattr(s, k, v)
    return s


def test_stop_loss_is_minus_one_r():
    df = _frame([(1.1, 1.1, 1.1, 1.1), (1.1000, 1.1005, 1.0975, 1.0978)])
    t = simulate_trade(df, 0, _setup(), EURUSD, _settings())
    assert t.exit_reason == "SL" and abs(t.r + 1.0) < 1e-9 and not t.reached_1r


def test_take_profit_is_plus_rr():
    df = _frame([(1.1, 1.1, 1.1, 1.1), (1.1000, 1.1045, 1.0995, 1.1044)])
    t = simulate_trade(df, 0, _setup(), EURUSD, _settings())
    assert t.exit_reason == "TP" and abs(t.r - 2.0) < 1e-9


def test_both_hit_same_bar_assumes_stop():
    df = _frame([(1.1, 1.1, 1.1, 1.1), (1.1000, 1.1050, 1.0970, 1.1000)])
    t = simulate_trade(df, 0, _setup(), EURUSD, _settings())
    assert t.exit_reason == "SL"


def test_partial_then_breakeven():
    df = _frame([(1.1, 1.1, 1.1, 1.1),
                 (1.1000, 1.1021, 1.0995, 1.1015),   # reaches 1R (1.1020)
                 (1.1015, 1.1016, 1.0999, 1.1000)])  # back to entry -> break-even
    t = simulate_trade(df, 0, _setup(), EURUSD, _settings())
    assert t.reached_1r
    assert t.exit_reason == "PARTIAL 1R + BREAKEVEN"
    assert abs(t.r - 0.5) < 1e-9


def test_sell_pays_spread_on_exit():
    df = _frame([(1.1, 1.1, 1.1, 1.1), (1.1000, 1.1015, 1.0990, 1.1012)])
    df["spread"] = 10   # 10 points = 0.0001
    s = _setup(Direction.SELL, entry=1.1000, stop=1.1020)
    t = simulate_trade(df, 0, s, EURUSD, _settings())
    # ask high = 1.1016 < stop; trade still open -> closed at end at ask 1.1013
    assert t.exit_reason == "END OF DATA"
    assert abs(t.r - (1.1000 - 1.1013) / 0.0020) < 1e-9


def test_commission_reduces_r():
    df = _frame([(1.1, 1.1, 1.1, 1.1), (1.1000, 1.1045, 1.0995, 1.1044)])
    t = simulate_trade(df, 0, _setup(), EURUSD, _settings(commission_per_lot=7.0))
    # loss per lot at the stop = 200 points * $1 = $200 -> 7/200 = 0.035R
    assert abs(t.r - (2.0 - 0.035)) < 1e-9


def test_day_end_closes_trade():
    df = _frame([(1.1, 1.1, 1.1, 1.1), (1.1000, 1.1010, 1.0995, 1.1005),
                 (1.1010, 1.1012, 1.1001, 1.1008)])
    df.loc[df.index[2], "day_end"] = True
    t = simulate_trade(df, 0, _setup(), EURUSD, _settings())
    assert t.exit_reason == "DAY END" and abs(t.r - 0.5) < 1e-9


def test_end_to_end_backtest_runs():
    m15 = synthetic_ohlc(n=6000, seed=11)
    s = Settings()
    s.entry_timeframe, s.bias_timeframe, s.min_rr = "M15", "H1", 2.0
    s.strategies = ["trend_pullback", "opening_range_breakout", "level_sweep_reversal", "squeeze_breakout"]
    trades = run_market(m15, resample(m15, "H1"), "EURUSD", EURUSD, s)
    assert trades
    for a, b in zip(trades, trades[1:]):
        assert b.entry_time > a.exit_time or b.entry_time >= a.exit_time  # one at a time
    df = apply_portfolio(trades, s, min_score=0)
    rep = report(df)
    assert rep["overall"]["trades"] == len(df) > 0
    assert (df["r"] >= -1.5).all()   # stops can only slip by costs


def _fake_trades(n, signal: bool, seed=0):
    rng = np.random.default_rng(seed)
    out = []
    times = pd.date_range("2025-01-01", periods=n, freq="4h", tz="UTC")
    for k in range(n):
        x = float(rng.normal())
        noise = float(rng.normal())
        p = 1 / (1 + np.exp(-2.5 * x)) if signal else 0.45
        y = bool(rng.random() < p)
        out.append(BTTrade("EURUSD", "trend_pullback", "BUY", times[k], times[k], times[k],
                           1.1, 1.09, 1.12, "TP" if y else "SL", 1.0 if y else -1.0, y, 70.0,
                           {"x": x, "noise": noise}))
    return out


def test_learner_accepts_real_pattern():
    model, rep = train(_fake_trades(1500, signal=True))
    assert rep.accepted and model is not None
    assert rep.oos_auc > 0.7
    assert rep.top_features[0][0] == "x"


def test_learner_rejects_noise():
    model, rep = train(_fake_trades(1500, signal=False, seed=5))
    assert not rep.accepted and model is None


def test_learner_needs_enough_data():
    model, rep = train(_fake_trades(100, signal=True))
    assert model is None and "Not enough" in rep.message
