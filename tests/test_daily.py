"""Tests for the once-a-day strategies, instructions and the 'what if I had started on...' calculator."""
import numpy as np
import pandas as pd
import pytest

from traderassist.daily import data
from traderassist.daily.instructions import make_card
from traderassist.daily.markets import BY_TICKER, MARKETS, POPULAR, CostModel, Market
from traderassist.daily.strategies import (BY_KEY, STRATEGIES, Strategy, prepare, run_all, simulate,
                                           trade_return)
from traderassist.daily.verdicts import judge
from traderassist.daily.whatif import combine, follow


def frame(closes, start="2024-01-01", spread=0.0, gaps=None):
    """Business-day OHLC frame; open = previous close unless a gap is given."""
    closes = np.asarray(closes, float)
    idx = pd.bdate_range(start, periods=len(closes))
    opens = np.r_[closes[0], closes[:-1]]
    if gaps:
        for i, v in gaps.items():
            opens[i] = v
    hi = np.maximum(opens, closes) * (1 + spread)
    lo = np.minimum(opens, closes) * (1 - spread)
    return pd.DataFrame({"open": opens, "high": hi, "low": lo, "close": closes}, index=idx)


FREE = Market("TEST", "Test market", "futures", "", False)


@pytest.fixture(autouse=True)
def no_costs(monkeypatch):
    monkeypatch.setattr(Market, "costs", property(lambda self: CostModel(0.0, 0.0, 0.0)))


def random_walk(n=1500, seed=1):
    rng = np.random.default_rng(seed)
    return 100 * np.exp(np.cumsum(rng.normal(0.0003, 0.012, n)))


class Scripted(Strategy):
    """Buys at the close of chosen days, sells at the close of others."""
    key, name = "scripted", "Scripted"

    def __init__(self, buys, sells, stop=None):
        self.buys, self.sells, self._stop = set(buys), set(sells), stop

    def entry(self, A, i):
        return 1 if i in self.buys else 0

    def exit(self, A, i, pos):
        return i in self.sells

    def stop(self, A, i, sign):
        return self._stop


# ----------------------------------------------------------------------------- markets
def test_market_list():
    assert len(MARKETS) == 201
    assert all(t in BY_TICKER for t in POPULAR)
    assert BY_TICKER["GC=F"].name == "Gold" and BY_TICKER["GC=F"].hfm == "XAUUSD"
    assert BY_TICKER["EURUSD=X"].hfm == "EURUSD"
    assert BY_TICKER["BTC-USD"].trades_weekends


def test_costs_reduce_returns():
    c = CostModel(0.001, -0.05, -0.05)
    assert trade_return(c, 1, 100, 100, 0) < 0
    assert trade_return(c, 1, 100, 100, 365) == pytest.approx(trade_return(c, 1, 100, 100, 0) - 0.05)
    assert trade_return(CostModel(0, 0, 0), -1, 100, 90, 0) == pytest.approx(0.10)


# ----------------------------------------------------------------------------- simulator mechanics
def test_trades_fill_at_next_open():
    df = frame([100, 101, 102, 103, 104, 105, 106], gaps={2: 101.5, 5: 104.5})
    A = prepare(df)
    res = simulate(A, Scripted(buys=[1], sells=[4]), FREE)
    t = res.trades[0]
    assert (t.entry_i, t.entry_price) == (2, 101.5)
    assert (t.exit_i, t.exit_price, t.reason) == (5, 104.5, "RULE")
    assert t.ret == pytest.approx(104.5 / 101.5 - 1)
    assert res.today.action == "WAIT"


def test_stop_fills_at_stop_or_gap():
    df = frame([100, 100, 100, 95, 100, 100])
    A = prepare(df)
    t = simulate(A, Scripted(buys=[1], sells=[], stop=97.0), FREE).trades[0]
    assert t.reason == "STOP" and t.exit_price == 97.0 and t.exit_i == 3
    df = frame([100, 100, 100, 90, 90], gaps={3: 92})        # gaps straight past the stop
    t = simulate(prepare(df), Scripted(buys=[1], sells=[], stop=97.0), FREE).trades[0]
    assert t.exit_price == 92


def test_today_actions():
    df = frame([100] * 6)
    A = prepare(df)
    assert simulate(A, Scripted(buys=[5], sells=[]), FREE).today.action == "NEW"
    r = simulate(A, Scripted(buys=[1], sells=[5]), FREE)
    assert r.today.action == "CLOSE" and r.trades[-1].is_open
    r = simulate(A, Scripted(buys=[1], sells=[]), FREE)
    assert r.today.action == "HOLD" and r.today.open_trade is r.trades[-1]


@pytest.mark.parametrize("strat", STRATEGIES, ids=lambda s: s.key)
def test_no_look_ahead(strat):
    """Cutting off the future must not change any trade that had already closed."""
    df = frame(random_walk(), start="2017-01-02")
    full = simulate(prepare(df), strat, FREE)
    cut = 1100
    part = simulate(prepare(df.iloc[:cut]), strat, FREE)
    closed = [t for t in part.trades if not t.is_open]
    assert closed == full.trades[:len(closed)]
    # the trade open at the cut is the same entry in the full history
    if part.trades and part.trades[-1].is_open:
        ot = part.trades[-1]
        twin = full.trades[len(closed)]
        assert (twin.entry_i, twin.sign) == (ot.entry_i, ot.sign)


@pytest.mark.parametrize("strat", STRATEGIES, ids=lambda s: s.key)
def test_every_strategy_runs_and_cards_match(strat):
    df = frame(random_walk(), start="2017-01-02")
    res = simulate(prepare(df), strat, FREE)
    assert res.trades, strat.key
    for a, b in zip(res.trades, res.trades[1:]):
        assert b.entry_i >= a.exit_i                       # one trade at a time
    assert all(t.sign > 0 for t in res.trades) or strat.can_sell
    card = make_card(res)
    open_t = res.trades[-1] if res.trades[-1].is_open else None
    if res.today.action == "HOLD":
        assert open_t is not None and card.title.startswith("KEEP")
    if res.today.action in ("WAIT", "NEW"):
        assert open_t is None
    assert card.steps and card.title
    # the order slip: one stamp word, a short headline, and the figures to type into the HFM app
    stamps = {"NEW": ("BUY", "SELL"), "CLOSE": ("CLOSE",), "REVERSE": ("CLOSE + BUY", "CLOSE + SELL"),
              "HOLD": ("KEEP",), "WAIT": ("NOTHING TO DO",)}
    assert card.stamp in stamps[res.today.action] and card.headline
    labels = [k for k, _ in card.figures]
    if res.today.action in ("NEW", "HOLD", "REVERSE"):
        assert "Stop loss" in labels
    if res.today.action == "WAIT":
        assert card.figures == []


def test_order_slip_for_each_action():
    df = frame([100] * 6)
    A = prepare(df)
    new = make_card(simulate(A, Scripted(buys=[5], sells=[]), FREE))
    assert (new.stamp, new.action) == ("BUY", "NEW") and new.headline.startswith("Open a BUY trade")
    assert ("Price, about", "100.00") in new.figures
    close = make_card(simulate(A, Scripted(buys=[1], sells=[5]), FREE))
    assert close.stamp == "CLOSE" and "Result so far" in dict(close.figures)
    hold = make_card(simulate(A, Scripted(buys=[1], sells=[]), FREE))
    assert hold.stamp == "KEEP" and hold.headline.startswith("Keep your BUY trade open")


def test_summary_has_prices_and_scorecard(tmp_path, monkeypatch):
    """The saved summary carries each market's latest price and the scorecards, so pages open instantly."""
    from traderassist.daily import engine
    df = frame(random_walk(2600), start="2016-01-04")
    monkeypatch.setattr(engine.data, "load_raw", lambda t: df if t == "GC=F" else None)
    out = engine.summarize_market("GC=F")
    close, change, day = out["price"]
    assert close == pytest.approx(df["close"].iloc[-1])
    assert change == pytest.approx((df["close"].iloc[-1] / df["close"].iloc[-2] - 1) * 100)
    assert pd.Timestamp(day).date() == df.index[-1].date()
    reps = engine.build_reports({"GC=F": out})
    assert set(reps) == {"recent", "all", "forward"}
    assert {v.key for v in reps["all"].verdicts} == {s.key for s in STRATEGIES if not s.benchmark}


def test_strategy_rules_on_simple_prices():
    # breakout: flat then a jump -> a 55-day breakout buy
    closes = [100.0] * 80 + [110.0] * 5
    df = frame(closes)
    r = simulate(prepare(df), BY_KEY["turtle_55_20"], FREE)
    assert r.trades and r.trades[0].direction == "BUY" and r.trades[0].entry_i == 81
    # turn of month: buys on the open of the last trading day of a month
    df = frame(np.linspace(100, 110, 70), start="2024-01-01")
    r = simulate(prepare(df), BY_KEY["turn_of_month"], FREE)
    t = r.trades[0]
    assert t.entry_date == pd.Timestamp("2024-01-31")
    assert t.exit_date == pd.Timestamp("2024-02-06")       # 4th trading day of February
    # sell in May: in from November to May
    df = frame(np.linspace(100, 120, 400), start="2023-06-01")
    t = simulate(prepare(df), BY_KEY["sell_in_may"], FREE).trades[0]
    assert t.entry_date == pd.Timestamp("2023-11-01") and t.exit_date == pd.Timestamp("2024-05-01")


def test_buy_and_hold_matches_price_change():
    df = frame(random_walk(), start="2017-01-02")
    res = simulate(prepare(df), BY_KEY["buy_hold"], FREE)
    w = follow(res, prepare(df), "2020-01-01", 1000)
    sub = df[df.index >= "2020-01-01"]
    assert w.final_money == pytest.approx(1000 * sub.close.iloc[-1] / sub.open.iloc[0])


# ----------------------------------------------------------------------------- what if
def test_what_if_compounds_exactly():
    # trade 1: buy 100 -> 110 (+10%), trade 2: buy 110 -> 99 (-10%)
    closes = [100, 100, 100, 110, 110, 110, 110, 99, 99, 99]
    df = frame(closes)
    A = prepare(df)
    res = simulate(A, Scripted(buys=[1, 4], sells=[3, 7]), FREE)
    w = follow(res, A, df.index[0], 1000)
    assert [round(t.profit, 6) for t in w.trades] == [100.0, -110.0]
    assert w.final_money == pytest.approx(990.0)
    assert w.wins == 1 and w.losses == 1
    half = follow(res, A, df.index[0], 1000, share=0.5)
    assert half.final_money == pytest.approx(1000 + 50 - 0.1 * 525)
    assert w.biggest_drop == pytest.approx(10.0)


def test_what_if_joins_open_trade_at_start_date():
    closes = [100, 100, 100, 104, 108, 120, 120]
    df = frame(closes)
    A = prepare(df)
    res = simulate(A, Scripted(buys=[1], sells=[5]), FREE)       # in at open[2]=100, out at open[6]=120
    w = follow(res, A, df.index[4], 1000)                         # start mid-trade: join at open[4]=104
    t = w.trades[0]
    assert t.joined and t.entry_price == 104
    assert w.final_money == pytest.approx(1000 * 120 / 104)
    assert w.curve.index[0] == df.index[4]


def test_what_if_start_after_everything():
    df = frame([100] * 5)
    A = prepare(df)
    res = simulate(A, Scripted(buys=[], sells=[]), FREE)
    w = follow(res, A, "2030-01-01", 500)
    assert w.final_money == 500 and w.curve.empty


def test_combine_splits_money():
    df = frame([100, 100, 100, 110, 110])
    A = prepare(df)
    res = simulate(A, Scripted(buys=[1], sells=[3]), FREE)
    flat = simulate(A, Scripted(buys=[], sells=[]), FREE)
    tot = combine([follow(res, A, df.index[0], 500), follow(flat, A, df.index[0], 500)], 1000)
    assert tot.final_money == pytest.approx(1050)


# ----------------------------------------------------------------------------- data + verdicts
def test_incomplete_day_dropped():
    df = frame([1, 2, 3], start="2026-12-08")                    # Tue, Wed, Thu
    stock, coin = BY_TICKER["AAPL"], BY_TICKER["BTC-USD"]
    morning = pd.Timestamp("2026-12-10 10:00", tz="UTC")
    night = pd.Timestamp("2026-12-10 23:00", tz="UTC")
    assert len(data.completed(df, stock, morning)) == 2
    assert len(data.completed(df, stock, night)) == 3
    assert len(data.completed(df, coin, night)) == 2               # crypto day ends at midnight UTC
    assert len(data.completed(df, stock, pd.Timestamp("2026-12-11 01:00", tz="UTC"))) == 3


def test_verdicts_pool_markets():
    df = frame(random_walk(3000), start="2008-01-01")
    A = prepare(df)
    res = {s.key: simulate(A, s, FREE) for s in STRATEGIES}
    summ = {"TEST": {"trades": {k: (np.array([t.entry_date for t in r.trades if not t.is_open], dtype="datetime64[ns]"),
                                    np.array([t.ret for t in r.trades if not t.is_open]))
                                for k, r in res.items()},
                     "hold": {"all": 1.5, "recent": 1.2, "forward": 1.0}}}
    rep = judge(summ, "all")
    keys = {v.key for v in rep.verdicts}
    assert "buy_hold" not in keys and len(keys) == len(STRATEGIES) - 1
    assert all(v.markets <= 1 for v in rep.verdicts)


WINDOW_SCRIPT = r"""
import os, sys
os.environ["QT_QPA_PLATFORM"] = "offscreen"
tmp = sys.argv[1]
from pathlib import Path
from traderassist.daily import data as d
from traderassist.ui import app_state, common
d.data_dir = lambda: Path(tmp)
common.app_dir = lambda: Path(tmp)
app_state.AppState.refresh = lambda self, force=False: False
from PySide6.QtWidgets import QApplication
from traderassist.config import Settings
app = QApplication([])
from traderassist.ui.app_window import PAGES, AppWindow
w = AppWindow(Settings())
for key, *_ in PAGES:
    if key != "mt5":
        w.show_page(key)
        app.processEvents()
w.close()                    # waits for background work (e.g. the Markets page loading prices)
app.processEvents()
print("PAGES OK", flush=True)
w.deleteLater()              # shut Qt down in order (a hard exit can crash its display plugin)
app.processEvents()
del w
if hasattr(app, "shutdown"):
    app.shutdown()
del app
"""


def test_app_window_pages_open(tmp_path):
    """Every page of the one app window can be built and shown without MT5 or a network connection.

    Runs in its own process so a Qt window never outlives the test session."""
    import os
    import subprocess
    import sys
    from pathlib import Path
    src = str(Path(__file__).resolve().parents[1] / "src")      # works whether or not the package is installed
    env = {**os.environ, "PYTHONPATH": os.pathsep.join([src, os.environ.get("PYTHONPATH", "")])}
    r = subprocess.run([sys.executable, "-c", WINDOW_SCRIPT, str(tmp_path)], capture_output=True, text=True,
                       timeout=180, env=env)
    assert r.returncode == 0 and "PAGES OK" in r.stdout, r.stderr[-2000:]
