import json
import re
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from conftest import EURUSD
from traderassist.data import resample, synthetic_ohlc
from traderassist.swing import SwapCost
from traderassist.tracker.report import build, write_csv, write_html
from traderassist.tracker.scenarios import SCENARIO_KEYS, SCENARIOS, classify, compute_symbol, stats
from traderassist.tracker.universe import canonical_market, classify as classify_symbol


@pytest.fixture(scope="module")
def data():
    m15 = synthetic_ohlc(n=12000, seed=31, timeframe="M15", start="2025-06-02")
    h1_long = synthetic_ohlc(n=14000, seed=32, timeframe="H1", start="2024-06-03")
    return {"M15": m15, "H1": resample(m15, "H1"), "H4": resample(h1_long, "H4"), "D1": resample(h1_long, "D1")}


def _job(data, lo=None, hi=None):
    return {"symbol": "EURUSD", "market": "EURUSD", "data": data, "spec": EURUSD,
            "swap": SwapCost(-0.00002, -0.00001, 2), "p75": 12.0, "median": 10.0, "lo": lo, "hi": hi}


def test_scenario_registry_complete():
    assert len(SCENARIOS) == len(set(SCENARIO_KEYS)) == 2 * (4 * 6 + 4 + 2) + 4 + 4
    assert {s["family"] for s in SCENARIOS} == {"intraday", "swing", "effect"}


def test_compute_symbol_runs_every_family_and_respects_window(data):
    lo = pd.Timestamp("2025-09-01", tz="UTC")
    hi = pd.Timestamp("2025-11-01", tz="UTC")
    res = compute_symbol(_job(data, lo, hi))
    assert not res["errors"], res["errors"]
    fams = {k.split(":")[0] if ":" in k else "intraday" for k in res["results"]}
    assert fams == {"intraday", "swing", "effect"}
    for key, df in res["results"].items():
        if len(df):
            t = pd.to_datetime(df["time"])
            t = t.dt.tz_localize("UTC") if t.dt.tz is None else t
            assert (t >= lo).all() and (t < hi).all(), key


def test_forward_slice_matches_full_history(data):
    """Forward results from the short warm-up window must equal those from full history."""
    from traderassist.tracker import universe
    lo = pd.Timestamp("2025-10-01", tz="UTC")
    full = compute_symbol(_job(data, lo, None))["results"]
    orig = universe.FORWARD_START
    try:
        universe.FORWARD_START = lo
        sliced_data = universe.forward_slice(data)
    finally:
        universe.FORWARD_START = orig
    part = compute_symbol(_job(sliced_data, lo, None))["results"]
    checked = 0
    for key in ("donchian_trend|H1|E3_fixed3R", "trend_pullback|M15|E1_fixed2R", "swing:turtle_20_10"):
        if key in full and key in part and len(full[key]):
            a, b = full[key].reset_index(drop=True), part[key].reset_index(drop=True)
            n = min(len(a), len(b))
            assert n > 0
            assert np.allclose(a["r"].iloc[:n], b["r"].iloc[:n], atol=1e-6), key
            checked += 1
    assert checked >= 1


def test_classify_thresholds():
    assert classify({"n": 10, "avg": 1, "t": 5}) == "too_few"
    assert classify({"n": 50, "avg": -0.1, "t": -1}) == "losing"
    assert classify({"n": 50, "avg": 0.1, "t": 0.5}) == "not_proven"
    assert classify({"n": 50, "avg": 0.1, "t": 1.5}) == "promising"
    assert classify({"n": 50, "avg": 0.1, "t": 2.5}) == "holding_up"
    s = stats([1, -1, 2, -1, -1])
    assert s["n"] == 5 and s["worst_streak"] == 2 and abs(s["pf"] - 1.0) < 1e-12


def test_symbol_classification():
    assert classify_symbol("Forex\\Majors\\EURUSD", "EURUSD") == "forex"
    assert classify_symbol("Indices\\USA100", "USA100") == "indices"
    assert classify_symbol("Crypto\\#BTCUSD", "#BTCUSD") == "crypto"
    assert classify_symbol("Metals\\XAUUSD", "XAUUSD") == "metals"
    assert classify_symbol("Stocks\\US\\AAPL", "#AAPL") == "stocks"
    assert canonical_market("USA100") == "NAS100" and canonical_market("#BTCUSD") == "BTCUSD"


def test_report_builds_and_html_embeds_data(data, tmp_path):
    lo = pd.Timestamp("2025-10-01", tz="UTC")
    fwd = {"EURUSD": compute_symbol(_job(data, lo, None))["results"]}
    base = {"EURUSD": compute_symbol(_job(data, None, lo))["results"]}
    meta = {"EURUSD": SimpleNamespace(market="EURUSD", cls="forex", description="Euro vs US Dollar", p75=12.0)}
    info = {"updated": "now", "markets": 1, "deep": 1, "forward_days": 6, "fwd_trades": 1, "base_trades": 1,
            "note": "", "errors": {}}
    rep = build(meta, fwd, base, info)
    assert len(rep["families"]) == len(SCENARIOS)
    assert rep["combos"] and all(c["s"] == "EURUSD" for c in rep["combos"])
    page = write_html(rep, tmp_path / "dashboard.html")
    html = page.read_text(encoding="utf-8")
    payload = re.search(r'<script id="data" type="application/json">(.*?)</script>', html, re.S).group(1)
    back = json.loads(payload.replace("<\\/", "</"))
    assert back["scenario_count"] == len(SCENARIOS)
    write_csv(rep, tmp_path / "r.csv")
    assert len(pd.read_csv(tmp_path / "r.csv")) == len(rep["combos"])


# ------------------------------------------------------------------ public data
from traderassist.short_effects import Costs, intraday_momentum
from traderassist.tracker import public_data as pdp


def _yf_frame(index):
    n = len(index)
    c = np.linspace(100, 110, n)
    return pd.DataFrame({"Open": c, "High": c + 1, "Low": c - 1, "Close": c, "Adj Close": c,
                         "Volume": np.full(n, 1000.0)}, index=index)


def test_normalize_intraday_converts_to_utc():
    idx = pd.date_range("2026-11-02 09:30", periods=7, freq="1h", tz="America/New_York")
    d = pdp.normalize(_yf_frame(idx), daily=False)
    assert str(d.index.tz) == "UTC"
    assert d.index[0] == pd.Timestamp("2026-11-02 14:30", tz="UTC")
    assert list(d.columns) == ["open", "high", "low", "close", "tick_volume", "spread"]


def test_normalize_daily_stamps_midday_utc_so_dates_never_shift():
    idx = pd.DatetimeIndex(pd.bdate_range("2026-11-02", periods=5))      # naive dates, like yfinance daily
    d = pdp.normalize(_yf_frame(idx), daily=True)
    assert d.index[0] == pd.Timestamp("2026-11-02 12:00", tz="UTC")
    from traderassist.analysis.sessions import trading_day
    assert list(pd.DatetimeIndex(trading_day(d.index)).day_of_week) == [0, 1, 2, 3, 4]


def test_cost_spread_scales_with_price_and_meta():
    m = pdp.make_meta("BTC-USD", "Bitcoin", "crypto", 90000.0)
    assert m.cost_frac == 0.001 and m.swap.triple_weekday == -1 and m.market == "BTCUSD"
    idx = pd.date_range("2026-11-02", periods=3, freq="1D", tz="UTC")
    df = pd.DataFrame({"open": 1.0, "high": 1.0, "low": 1.0, "close": [100.0, 200.0, 400.0],
                       "tick_volume": 0.0, "spread": 0.0}, index=idx)
    out = pdp.add_cost_spread(df, 0.001, 0.01)
    assert list(out["spread"] * 0.01) == [0.1, 0.2, 0.4]                 # 0.1% of each bar's price
    assert pdp.make_meta("AAPL", "Apple", "stocks", 230).market == "US30"
    assert pdp.make_meta("^GDAXI", "DAX", "indices", 23000).market == "GER40"


def test_universe_covers_every_class_without_duplicates():
    u = pdp.universe()
    assert len(u) == len({t for t, _, _ in u}) >= 190
    assert {c for _, _, c in u} == set(pdp.COSTS)


def test_fractional_costs_and_half_hour_grid():
    c = Costs(0.0, 0.0, frac_spread=0.001, frac_slip=0.00025)
    assert abs(c.round_trip(200.0) - 0.3) < 1e-12
    # US-exchange hourly bars on a :30 grid must still produce intraday-momentum trades
    days = pd.bdate_range("2026-11-02", periods=4)
    idx = [pd.Timestamp(d).tz_localize("America/New_York") + pd.Timedelta(hours=h, minutes=30)
           for d in days for h in range(9, 16)]
    bars = pdp.normalize(_yf_frame(pd.DatetimeIndex(idx)), daily=False)
    tr = intraday_momentum(bars, Costs(0, 0), 60)
    assert len(tr) == 3


def test_pooled_t_counts_each_week_once():
    """100 markets making the SAME trade in the same week are one piece of evidence, not 100."""
    from traderassist.tracker.report import pooled_stats
    rng = np.random.default_rng(3)
    weeks = pd.date_range("2024-01-01", periods=60, freq="W-MON", tz="UTC")
    shared = rng.normal(0.05, 1.0, len(weeks))                         # identical across markets
    frames = [pd.DataFrame({"time": weeks, "r": shared}) for _ in range(100)]
    st = pooled_stats(frames)
    single = pooled_stats(frames[:1])
    assert st["n"] == 6000
    assert abs(st["t"] - single["t"]) < 1e-9                          # pooling adds no false confidence
    assert abs(st["t_trades"]) > abs(st["t"]) * 5                      # the naive per-trade t is inflated


def test_recent_period_only_uses_last_ten_years():
    from traderassist.tracker.report import RECENT_START, recent_slice
    old = pd.DataFrame({"time": pd.date_range("2000-01-03", periods=60, freq="W", tz="UTC"), "r": -1.0})
    new = pd.DataFrame({"time": pd.date_range(RECENT_START + pd.Timedelta(days=1), periods=60, freq="W"), "r": 1.0})
    base = {"X": {"k": pd.concat([old, new], ignore_index=True)}, "OLDONLY": {"k": old}}
    rec = recent_slice(base)
    assert list(rec) == ["X"] and len(rec["X"]["k"]) == 60 and (rec["X"]["k"]["r"] == 1.0).all()


def test_report_has_recent_period(data):
    lo = pd.Timestamp("2025-10-01", tz="UTC")
    base = {"EURUSD": compute_symbol(_job(data, None, lo))["results"]}
    meta = {"EURUSD": SimpleNamespace(market="EURUSD", cls="forex", description="Euro", p75=12.0)}
    rep = build(meta, {}, base, {"markets": 1})
    assert set(rep["chance"]) == {"fwd", "rec", "base"} and "rec_trades" in rep["run"]
    assert all("rec" in f and "rec_classes" in f for f in rep["families"])
    assert all(len(c["r"]) == 5 and c["r"][0] <= c["b"][0] for c in rep["combos"])
