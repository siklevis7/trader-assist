from datetime import datetime, timezone

import pytest

from traderassist.config import Settings
from traderassist.models import AccountInfo, AccountKind, Direction, Quote, Setup, SymbolSpec

EURUSD = SymbolSpec(name="EURUSD", digits=5, point=0.00001, tick_size=0.00001, tick_value=1.0,
                    volume_min=0.01, volume_max=100.0, volume_step=0.01, stops_level=10,
                    contract_size=100_000)
XAUUSD = SymbolSpec(name="XAUUSD", digits=2, point=0.01, tick_size=0.01, tick_value=1.0,
                    volume_min=0.01, volume_max=50.0, volume_step=0.01, stops_level=0,
                    contract_size=100)


@pytest.fixture
def settings():
    s = Settings()
    s.min_rr = 2.0
    s.validate()
    return s


@pytest.fixture
def account():
    return AccountInfo(login=1, kind=AccountKind.DEMO, currency="USD", balance=10_000.0,
                       equity=10_000.0, margin_free=10_000.0, leverage=500)


@pytest.fixture
def buy_setup():
    return Setup(symbol="EURUSD", strategy="trend_pullback", direction=Direction.BUY,
                 entry=1.10000, stop=1.09800, target=1.10450,
                 bar_time=datetime(2026, 1, 5, 9, tzinfo=timezone.utc), reasons=["test"])


@pytest.fixture
def quote():
    return Quote("EURUSD", bid=1.09999, ask=1.10001, time=datetime.now(timezone.utc))


def lpl_from(spec):
    def fn(symbol, direction, entry, stop):
        return abs(entry - stop) / spec.tick_size * spec.tick_value
    return fn
