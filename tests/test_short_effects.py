import numpy as np
import pandas as pd

from traderassist.data import server_to_utc
from traderassist.short_effects import Costs, intraday_momentum, pre_fomc, turn_of_month
from traderassist.swing import SwapCost

NOCOST = Costs(0.0, 0.0)
NOSWAP = SwapCost(0.0, 0.0, 4)


def _h1(days, price_fn):
    """Hourly bars 08:00-16:00 New York for the given NY dates. price_fn(day, hour) -> open price."""
    rows, idx = [], []
    for day in days:
        for hour in range(8, 17):
            o = price_fn(day, hour)
            c = price_fn(day, hour + 1)
            rows.append((o, max(o, c), min(o, c), c, 100.0, 0.0))
            idx.append(pd.Timestamp(day).tz_localize("America/New_York") + pd.Timedelta(hours=hour))
    df = pd.DataFrame(rows, columns=["open", "high", "low", "close", "tick_volume", "spread"],
                      index=pd.DatetimeIndex(idx).tz_convert("UTC"))
    df.index.name = "time"
    return df


def test_intraday_momentum_direction_and_return():
    days = pd.bdate_range("2024-03-04", periods=3)
    # day 2: up from yesterday's 16:00 (100) to 10:00 (101) -> buy 15:00 (102) -> 16:00 (103)
    def px(day, hour):
        if day == days[0]:
            return 100.0
        if day == days[1]:
            return {8: 100, 9: 100.5, 10: 101, 15: 102, 16: 103}.get(hour, 101.5)
        return {8: 103, 9: 102.5, 10: 102, 15: 101, 16: 100}.get(hour, 101.5)   # down -> sell
    tr = intraday_momentum(_h1(days, px), NOCOST, 60)
    assert list(tr["sign"]) == [1, -1]
    assert abs(tr["gross"].iloc[0] - (103 / 102 - 1)) < 1e-12
    assert abs(tr["gross"].iloc[1] - (101 - 100) / 101) < 1e-12        # short from 101 to 100
    costly = intraday_momentum(_h1(days, px), Costs(0.5, 0.1), 60)
    assert abs(costly["net"].iloc[0] - (1 / 102 - 0.7 / 102)) < 1e-12


def test_pre_fomc_window():
    days = pd.bdate_range("2024-01-29", periods=4)          # Mon..Thu; FOMC Wed 2024-01-31
    def px(day, hour):
        base = 100 + 2 * list(days).index(day)
        return base + 0.1 * hour
    tr = pre_fomc(_h1(days, px), NOCOST, NOSWAP, dates=["2024-01-31"])
    assert len(tr) == 1
    entry = 100 + 2 * 1 + 0.1 * 14     # Tue 14:00 open
    exit_ = 100 + 2 * 2 + 0.1 * 13     # Wed 13:00 open
    assert abs(tr["gross"].iloc[0] - (exit_ / entry - 1)) < 1e-12


def test_turn_of_month_window_and_swap():
    days = pd.bdate_range("2024-01-02", "2024-02-29")
    idx = server_to_utc(pd.Series(days))
    closes = np.arange(len(days), dtype=float) + 100
    d1 = pd.DataFrame({"open": closes - 0.5, "high": closes + 1, "low": closes - 1, "close": closes,
                       "tick_volume": 1.0, "spread": 0.0}, index=idx)
    tr = turn_of_month(d1, NOCOST, NOSWAP)
    assert len(tr) == 1
    jan_last = list(days).index(pd.Timestamp("2024-01-31"))
    feb3 = list(days).index(pd.Timestamp("2024-02-05"))       # Feb 1, 2, 5
    assert abs(tr["gross"].iloc[0] - (closes[feb3] / (closes[jan_last] - 0.5) - 1)) < 1e-12
    # 3 nights held (after Jan 31, Feb 1, Feb 2); Friday Feb 2 is the triple day for indices -> 5 nights
    sw = SwapCost(-0.0001, 0.0, 4)
    tr2 = turn_of_month(d1, NOCOST, sw)
    exp_swap = -0.0001 * (closes[jan_last] + closes[jan_last + 1] + 3 * closes[jan_last + 2])
    assert abs((tr2["net"].iloc[0] - tr2["gross"].iloc[0]) - exp_swap / (closes[jan_last] - 0.5)) < 1e-12
