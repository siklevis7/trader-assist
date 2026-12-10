import numpy as np
import pandas as pd

from traderassist.analysis.indicators import atr, rsi, swing_points
from traderassist.analysis.levels import round_step
from traderassist.data import resample, synthetic_ohlc
from traderassist.models import Direction
from traderassist.strategies import prepare, scan_frame
from traderassist.strategies.library import SESSION_ONLY


def _data(n=6000, seed=3):
    m15 = synthetic_ohlc(n=n, seed=seed, timeframe="M15")
    return m15, resample(m15, "H1")


def test_indicators_sane():
    df, _ = _data(1000)
    a = atr(df).dropna()
    assert (a > 0).all()
    r = rsi(df["close"]).dropna()
    assert r.between(0, 100).all()


def test_swing_points_no_lookahead():
    df, _ = _data(800)
    sh_full, _ = swing_points(df)
    sh_part, _ = swing_points(df.iloc[:500])
    pd.testing.assert_series_equal(sh_full.iloc[:500], sh_part, check_names=False)


def test_round_step():
    assert round_step(1.0850) == 0.005
    assert round_step(150.0) == 1.0 or round_step(150.0) == 0.5
    assert round_step(2650.0) in (10, 20)
    assert round_step(19500.0) == 100


def test_scan_produces_valid_setups():
    m15, h1 = _data()
    df = prepare(m15, h1, "EURUSD")
    setups = scan_frame(df, "EURUSD", point=0.00001, rr=2.0)
    assert setups, "expected at least some setups on 6000 synthetic bars"
    strategies = {s.strategy for _, s in setups}
    assert len(strategies) >= 2
    for i, s in setups:
        a = df["atr"].iloc[i]
        assert s.risk_distance >= 0.8 * a - 1e-12
        assert s.risk_distance <= 2.5 * a + 1e-12
        assert abs(s.rr - 2.0) < 1e-9
        if s.direction is Direction.BUY:
            assert s.stop < s.entry < s.target
        else:
            assert s.target < s.entry < s.stop
        assert 0 <= s.score <= 100
        if s.strategy in SESSION_ONLY:
            assert df["in_session"].iloc[i]


def test_signals_identical_with_future_data_removed():
    """The setups found on bar i must not change when bars after i are removed."""
    m15, h1 = _data()
    full = prepare(m15, h1, "EURUSD")
    full_setups = dict(scan_frame(full, "EURUSD", 0.00001))
    checked = 0
    for i in list(full_setups)[:: max(1, len(full_setups) // 12)]:
        cut_time = m15.index[i]
        part_m15 = m15[m15.index <= cut_time]
        part_h1 = resample(part_m15, "H1")
        # the last H1 bar is incomplete in live trading; drop it just like a live feed would
        # report it - align_htf only uses H1 bars whose close time has passed
        part = prepare(part_m15, part_h1, "EURUSD")
        ps = dict(scan_frame(part, "EURUSD", 0.00001, start=i))
        assert i in ps, f"setup at bar {i} disappeared without future data"
        a, b = full_setups[i], ps[i]
        assert (a.strategy, a.direction, round(a.entry, 6), round(a.stop, 6)) == \
               (b.strategy, b.direction, round(b.entry, 6), round(b.stop, 6))
        assert abs(a.score - b.score) < 1e-9
        checked += 1
    assert checked >= 5


def test_h1_trend_breakout_rules():
    h1 = synthetic_ohlc(n=6000, seed=9, timeframe="H1", vol=0.002)
    df = prepare(h1, resample(h1, "H4"), "NAS100", "H4")
    setups = scan_frame(df, "NAS100", 0.01, rr=3.0, strategies=["h1_trend_breakout"])
    assert setups
    for i, s in setups:
        row, prev = df.iloc[i], df.iloc[i - 1]
        assert abs(s.risk_distance - 2.0 * row.atr) < 1e-9          # 2 ATR stop
        assert abs(s.rr - 3.0) < 1e-9                                 # 3R target
        if s.direction is Direction.BUY:
            assert row.htf_bias == 1 and row.close > row.dc_hi20 and prev.close <= prev.dc_hi20
        else:
            assert row.htf_bias == -1 and row.close < row.dc_lo20 and prev.close >= prev.dc_lo20
        assert not row.day_end
    # the breakout level only uses the previous 20 bars
    i = 500
    assert df.dc_hi20.iloc[i] == df.high.iloc[i - 20:i].max()


def test_settings_upgrade_to_current_defaults(tmp_path):
    import json
    from traderassist.config import load_settings
    p = tmp_path / "settings.json"
    p.write_text(json.dumps({"entry_timeframe": "M15", "bias_timeframe": "H1", "min_score": 70,
                             "enabled_markets": ["EURUSD"], "risk_pct_demo": 0.8}))
    s = load_settings(p)
    assert s.strategies == ["h1_trend_breakout"] and s.entry_timeframe == "H1"
    assert s.enabled_markets == ["NAS100", "XAUUSD", "US30"]
    assert s.risk_pct_demo == 0.8          # personal risk choice is kept


def _check_no_future_htf(entry, h4, entry_tf):
    df = prepare(entry, h4, "NAS100", "H4", entry_tf=entry_tf)
    from traderassist.data import TIMEFRAME_MINUTES
    bar = pd.Timedelta(minutes=TIMEFRAME_MINUTES[entry_tf])
    h4_close_time = h4.index + pd.Timedelta(hours=4)
    for t in df.index[-300::7]:
        usable = h4[h4_close_time <= t + bar]          # H4 bars finished by this bar's close
        expected = usable["close"].iloc[-1] if len(usable) else np.nan
        got = df.loc[t, "htf_close"]
        assert (np.isnan(expected) and pd.isna(got)) or got == expected, f"future H4 data used at {t}"


def test_htf_alignment_never_uses_future_bars_with_irregular_history():
    """Regression: old daily-only history at the start made bars look 24h long (look-ahead)."""
    h1 = synthetic_ohlc(n=3000, seed=21, timeframe="H1", start="2024-03-04")
    h4 = resample(h1, "H4")
    daily = resample(synthetic_ohlc(n=2000, seed=22, timeframe="H1", start="2023-06-05"), "D1").iloc[:60]
    daily = daily[daily.index < h1.index[0]]
    irregular = pd.concat([daily, h1])                 # like HFM's pre-2017 "H1" history
    _check_no_future_htf(irregular, h4, "H1")
    # explicit timeframe not given: smallest gap must still be detected as 1 hour
    df = prepare(irregular, h4, "NAS100", "H4")
    assert df["htf_close"].iloc[-1] == prepare(irregular, h4, "NAS100", "H4", entry_tf="H1")["htf_close"].iloc[-1]


def test_htf_alignment_with_weekend_gap_at_start():
    h1 = synthetic_ohlc(n=3000, seed=23, timeframe="H1", start="2024-03-01 23:00")   # last Friday bar, then the weekend gap
    _check_no_future_htf(h1, resample(h1, "H4"), "H1")
