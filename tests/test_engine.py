"""End-to-end: engine + paper broker + journal, with a fake MT5 price feed."""
from datetime import datetime, timedelta, timezone

import pandas as pd
import pytest
from openpyxl import load_workbook

from conftest import EURUSD
from traderassist import MAGIC_NUMBER
from traderassist.broker.base import BrokerError, PriceSource
from traderassist.broker.paper import PaperBroker
from traderassist.config import Settings
from traderassist.data import resample, synthetic_ohlc
from traderassist.engine import Engine, Signal
from traderassist.journal import Journal
from traderassist.models import Direction, Quote, Setup


class FakeFeed(PriceSource):
    def __init__(self):
        self.bid = 1.10000
        self.spread = 0.00002
        self.m1 = pd.DataFrame(columns=["open", "high", "low", "close", "tick_volume", "spread"],
                               index=pd.DatetimeIndex([], tz="UTC", name="time"))
        self.m15 = synthetic_ohlc(n=800, seed=2)
        self.now = datetime.now(timezone.utc)

    def push_bar(self, low, high, close):
        """Add one completed M1 bar and move the clock past it."""
        t = pd.Timestamp(self.now).floor("min") + pd.Timedelta(minutes=1)
        self.m1.loc[t] = [self.bid, high, low, close, 100, 2]
        self.bid = close
        self.now = (t + pd.Timedelta(minutes=1, seconds=1)).to_pydatetime()

    def symbol_spec(self, symbol):
        return EURUSD

    def quote(self, symbol):
        return Quote(symbol, self.bid, self.bid + self.spread, datetime.now(timezone.utc))

    def rates(self, symbol, timeframe, count):
        if timeframe == "M1":
            return self.m1.tail(count)
        df = self.m15 if timeframe == "M15" else resample(self.m15, timeframe)
        return df.tail(count)

    def rates_range(self, symbol, timeframe, start, end):
        return self.rates(symbol, timeframe, 10_000)

    def resolve_symbol(self, market, aliases, override=""):
        return market if market == "EURUSD" else None


@pytest.fixture
def rig(tmp_path):
    s = Settings()
    s.enabled_markets = ["EURUSD"]
    s.day_end_close = False
    s.news_filter = False
    s.min_rr = 2.0
    s.partial_close_fraction = 0.5
    s.move_to_breakeven = True
    feed = FakeFeed()
    broker = PaperBroker(feed, tmp_path / "paper.json", starting_balance=10_000,
                         clock=lambda: feed.now)
    journal = Journal(tmp_path / "j.db", tmp_path / "journal.xlsx")
    eng = Engine(s, broker, journal)
    eng.resolve_markets()
    return s, feed, broker, journal, eng


def _inject(eng, feed):
    st = Setup("EURUSD", "trend_pullback", Direction.BUY, entry=1.10000, stop=1.09800,
               target=1.10400, bar_time=datetime.now(timezone.utc), reasons=["test"])
    st.score = 80
    sig = Signal(st, "EURUSD", datetime.now(timezone.utc) + timedelta(minutes=30))
    eng.signals[st.key] = sig
    eng.refresh_plan(sig)
    return st.key, sig


def test_place_partial_breakeven_and_journal(rig, tmp_path):
    s, feed, broker, journal, eng = rig
    assert eng.symbols == {"EURUSD": "EURUSD"}
    assert eng.missing == [m for m in []]
    key, sig = _inject(eng, feed)
    assert sig.plan is not None, sig.check_reasons
    tid = eng.place(key)
    pos = broker.positions(MAGIC_NUMBER)
    assert len(pos) == 1
    p = pos[0]
    assert p.sl == 1.098 and p.volume == sig.plan.volume
    risk_money = journal.trades().iloc[0].risk_money
    assert risk_money <= 100.0 + 1e-9                       # 1% of 10,000

    # price reaches 1R -> partial close and stop to break-even
    feed.push_bar(low=1.09995, high=1.10210, close=1.10205)
    eng.tick()
    pos = broker.positions(MAGIC_NUMBER)
    assert len(pos) == 1
    assert pos[0].volume < p.volume
    assert abs(pos[0].sl - p.open_price) < 1e-9

    # price falls back to entry -> stopped at break-even
    feed.push_bar(low=1.09990, high=1.10100, close=1.09995)
    eng.tick()
    assert broker.positions(MAGIC_NUMBER) == []
    t = journal.trades().iloc[0]
    assert t.status == "CLOSED"
    assert t.exit_reason == "PARTIAL 1R + BREAKEVEN"
    assert t.net > 0
    assert 0.4 < t.r_multiple < 0.55

    wb = load_workbook(tmp_path / "journal.xlsx")
    assert wb["Trades"].cell(row=2, column=17).value == "PARTIAL 1R + BREAKEVEN"
    assert wb["Summary"].cell(row=5, column=2).value == 1     # PAPER row, 1 trade


def test_stop_loss_full_loss(rig):
    s, feed, broker, journal, eng = rig
    key, sig = _inject(eng, feed)
    eng.place(key)
    feed.push_bar(low=1.09790, high=1.10010, close=1.09795)
    eng.tick()
    t = journal.trades().iloc[0]
    assert t.status == "CLOSED" and t.exit_reason == "SL"
    assert -1.05 < t.r_multiple <= -0.95
    st = eng.risk_state()
    assert st.realized_today == pytest.approx(t.net)
    assert st.consecutive_losses == 1


def test_expired_signal_cannot_be_placed(rig):
    s, feed, broker, journal, eng = rig
    key, sig = _inject(eng, feed)
    sig.expires = datetime.now(timezone.utc) - timedelta(seconds=1)
    eng.expire()
    with pytest.raises(BrokerError):
        eng.place(key)
    assert "EXPIRED" in journal.skipped().iloc[-1].reason


def test_daily_limit_blocks_new_signal(rig):
    s, feed, broker, journal, eng = rig
    s.daily_loss_limit_pct = 0.5
    key, sig = _inject(eng, feed)
    eng.place(key)
    feed.push_bar(low=1.09790, high=1.10010, close=1.09795)   # -1% loss
    eng.tick()
    feed.bid = 1.10000
    key2, sig2 = _inject(eng, feed)
    assert sig2.plan is None
    assert any("Daily loss limit" in r for r in sig2.check_reasons)
    with pytest.raises(BrokerError):
        eng.place(key2)


def test_scan_runs_on_feed(rig):
    s, feed, broker, journal, eng = rig
    s.min_score = 0
    s.entry_timeframe, s.bias_timeframe = "M15", "H1"
    new = eng.scan()          # may or may not find a setup on random data; must not crash
    assert isinstance(new, list)
    assert eng.scan() == []   # same closed bar -> nothing re-evaluated
