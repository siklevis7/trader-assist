import numpy as np
import pandas as pd

from conftest import EURUSD
from traderassist.data import resample, synthetic_ohlc
from traderassist.models import Direction
from traderassist.research import EXITS, ExitCfg, add_extra_indicators, run, simulate, stats
from traderassist.strategies import prepare


def _A(bars, spread=0.0):
    n = len(bars)
    a = np.array(bars, dtype=float)
    return {"open": a[:, 0], "high": a[:, 1], "low": a[:, 2], "close": a[:, 3],
            "spread": np.full(n, spread), "atr": np.full(n, 0.0010), "day_end": np.zeros(n, bool),
            "ema5": a[:, 3].copy()}


def test_fixed_target_and_stop():
    cfg = EXITS["E1_fixed2R"]
    up = _A([(1.1, 1.1, 1.1, 1.1), (1.1, 1.1045, 1.0995, 1.104)])
    assert simulate(up, 0, Direction.BUY, 1.098, cfg, EURUSD, 0)[0] == 2.0
    down = _A([(1.1, 1.1, 1.1, 1.1), (1.1, 1.1005, 1.0975, 1.0978)])
    assert simulate(down, 0, Direction.BUY, 1.098, cfg, EURUSD, 0)[0] == -1.0


def test_slippage_costs_both_sides():
    cfg = EXITS["E1_fixed2R"]
    down = _A([(1.1, 1.1, 1.1, 1.1), (1.1, 1.1005, 1.0975, 1.0978)])
    r, _, _ = simulate(down, 0, Direction.BUY, 1.098, cfg, EURUSD, extra_slip_pts=10)
    # entry 1.1001, exit 1.0979 -> -0.0022 / 0.0021
    assert abs(r - (-0.0022 / 0.0021)) < 1e-9


def test_partial_then_breakeven_matches_main_backtester():
    cfg = EXITS["E0_current"]
    A = _A([(1.1, 1.1, 1.1, 1.1), (1.1, 1.1021, 1.0995, 1.1015), (1.1015, 1.1016, 1.0999, 1.1)])
    r, _, why = simulate(A, 0, Direction.BUY, 1.098, cfg, EURUSD, 0)
    assert why == "SL" or why == "BE"
    assert abs(r - 0.5) < 1e-9


def test_mean_reversion_exit_on_ema5():
    cfg = ExitCfg("t", rr=None, exit_on_ema5=True)
    A = _A([(1.1, 1.1, 1.1, 1.1), (1.1, 1.1005, 1.0995, 1.1), (1.1, 1.1012, 1.0998, 1.101)])
    A["ema5"] = np.array([1.1005, 1.1005, 1.1005])
    r, k, why = simulate(A, 0, Direction.BUY, 1.098, cfg, EURUSD, 0)
    assert why == "EMA5" and k == 2 and abs(r - 0.5) < 1e-9


def test_run_on_synthetic_has_no_crash_and_one_position_at_a_time():
    m15 = synthetic_ohlc(n=5000, seed=4)
    frame = add_extra_indicators(prepare(m15, resample(m15, "H1"), "EURUSD"))
    for strat, ex in (("donchian_trend", "E4_trail"), ("rsi2_dip", "M1_ema5_intraday"),
                      ("trend_pullback", "E1_fixed2R")):
        tr = run(frame, "EURUSD", EURUSD, strat, EXITS[ex])
        assert (tr["exit_time"].shift(1).fillna(tr["signal_time"].min()) <= tr["signal_time"]).all()
        assert (tr["r"] > -1.6).all()
    s = stats(pd.Series([1.0, -1.0, 2.0]))
    assert s["n"] == 3 and abs(s["avg_r"] - 2 / 3) < 1e-9 and s["pf"] == 3.0
