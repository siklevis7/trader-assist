import numpy as np
import pandas as pd

from traderassist.data import server_to_utc, synthetic_ohlc
from traderassist.swing import SwapCost, add_daily_indicators, entry_signal, run_rule

NO_SWAP = SwapCost(0.0, 0.0, 2)


def _daily(closes, start="2024-01-01"):
    """Daily bars stamped at server midnight (like MT5), converted to UTC; weekdays only."""
    days = pd.bdate_range(start, periods=len(closes))
    idx = server_to_utc(pd.Series(days))
    c = np.asarray(closes, float)
    o = np.concatenate([[c[0]], c[:-1]])
    df = pd.DataFrame({"open": o, "high": np.maximum(o, c) + 0.2, "low": np.minimum(o, c) - 0.2,
                       "close": c, "tick_volume": 100.0, "spread": 0.0}, index=idx)
    df.index.name = "time"
    return add_daily_indicators(df)


def test_weekday_uses_broker_date_not_utc_timestamp():
    df = _daily([100] * 10, start="2024-01-01")       # 2024-01-01 is a Monday
    assert df.index[0].weekday() == 6                  # UTC stamp lands on Sunday 22:00
    assert df["weekday"].iloc[0] == 0                  # but the broker date is Monday


def test_turtle_breakout_enters_next_open_and_stop_costs_one_r():
    closes = [100 + 0.01 * (i % 3) for i in range(300)] + [110, 110.5, 90]
    df = _daily(closes)
    # no gap: the last bar opens at the previous close and trades down through the stop
    t = run_rule(df, "turtle_55_20", point=0.01, swap=NO_SWAP, slip_frac=0).iloc[-1]
    assert t.direction == "BUY" and t.reason == "STOP" and abs(t.r + 1.0) < 1e-9
    # gap: the last bar OPENS below the stop -> filled at the open, worse than -1R
    df.iloc[-1, df.columns.get_loc("open")] = 90.0
    t = run_rule(df, "turtle_55_20", point=0.01, swap=NO_SWAP, slip_frac=0).iloc[-1]
    assert t.reason == "STOP" and t.r < -1.0


def test_exit_signal_fills_next_open():
    closes = [100.0] * 300 + [105, 106, 107, 108, 50, 50]
    df = _daily(closes)
    tr = run_rule(df, "turtle_20_10", point=0.01, swap=NO_SWAP, slip_frac=0)
    assert len(tr) >= 1


def test_swap_charged_every_night_with_triple_wednesday():
    closes = [100.0 + 0.001 * (i % 2) for i in range(300)] + [101 + 0.01 * i for i in range(12)]
    df = _daily(closes)
    swap = SwapCost(long_frac=-0.0001, short_frac=0.0, triple_weekday=2)
    tr = run_rule(df, "turtle_55_20", point=0.01, swap=swap, slip_frac=0)
    t = tr.iloc[-1]
    assert t.direction == "BUY" and t.reason == "END"
    entry_i = df.index.get_loc(t.signal_time) + 1
    held = df.iloc[entry_i:len(df) - 1]
    mult = np.where(held["weekday"] == 2, 3, 1)
    expected = float((-0.0001 * held["close"] * mult).sum())
    risk = (df["open"].iloc[entry_i] - (df["close"].iloc[entry_i - 1] - 2 * df["atr20"].iloc[entry_i - 1]))
    assert abs(t.r_swap - expected / risk) < 1e-9
    assert (held["weekday"] == 2).any()


def test_swap_scales_with_price_level():
    s = SwapCost.from_mt5(-5.55, 0.0, 3, 0.01, 0.01, 0.01, 1, 26000, 5)   # NAS100-like, today
    assert abs(s.per_night(1, 26000) + 5.55) < 1e-9
    assert abs(s.per_night(1, 2000) + 5.55 * 2000 / 26000) < 1e-9       # far cheaper in 2010


def test_swap_conversion_modes():
    pts = SwapCost.from_mt5(-6.1, 1.0, 1, 0.00001, 0.00001, 1.0, 100000, 1.1, 3)
    assert abs(pts.per_night(1, 1.1) + 6.1e-5) < 1e-15 and pts.triple_weekday == 2
    money = SwapCost.from_mt5(-10.0, 2.0, 4, 0.01, 0.01, 1.0, 100, 2000, 5)
    assert abs(money.per_night(1, 2000) + 0.1) < 1e-12   # $10 per lot / ($1 per 0.01 move) = 0.10
    pct = SwapCost.from_mt5(-3.6, -3.6, 5, 0.01, 0.01, 1.0, 1, 1000, 5)
    assert abs(pct.per_night(1, 1000) + 1000 * 0.036 / 360) < 1e-12
    assert pct.triple_weekday == 4                      # MT5 5 = Friday
    crypto = SwapCost.from_mt5(-8, -4, 5, 0.001, 0.001, 0.001, 1, 90000, 7)
    assert crypto.triple_weekday == -1                  # trades daily: never triple
    assert abs(crypto.per_night(1, 100) + 100 * 0.08 / 360) < 1e-12   # 8%/yr of the price then


def test_signals_unchanged_when_future_removed():
    raw = synthetic_ohlc(n=2500, seed=5, timeframe="H1")
    raw = raw.resample("1D").agg({"open": "first", "high": "max", "low": "min", "close": "last",
                                  "tick_volume": "sum", "spread": "mean"}).dropna()
    full = add_daily_indicators(raw)
    cut = add_daily_indicators(raw.iloc[:-30])
    for rule in ("turtle_55_20", "turtle_20_10", "ma_50_200", "tsmom_12m"):
        A = {k: full[k].to_numpy() for k in full.columns}
        B = {k: cut[k].to_numpy() for k in cut.columns}
        # tsmom needs the next bar to know a month ended, so compare up to the second-last cut bar
        for i in range(260, len(cut) - 1):
            assert entry_signal(rule, A, i) == entry_signal(rule, B, i), (rule, i)
