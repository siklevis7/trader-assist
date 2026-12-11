"""'What if I had started on <date> with <money>?' - follows a strategy's trades exactly from a date.

Money model (chosen by the user): each trade uses a fixed share of the money you have when it opens
(default 100%, never borrowed money). The rest stays as cash and earns nothing. Profits and losses
compound: after a winning trade the next one uses a bit more money, after a loss a bit less.

If a trade was already open on the start date, you join it at that day's opening price, because on
that day the strategy would have told you "you should be holding a BUY/SELL".
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from .markets import Market
from .strategies import SimResult, Trade, trade_return


@dataclass
class MoneyTrade:
    ticker: str
    market: str
    direction: str
    entry_date: pd.Timestamp
    entry_price: float
    exit_date: pd.Timestamp | None
    exit_price: float
    stop: float | None
    invested: float
    profit: float              # money made or lost on this trade, after all costs
    pct: float                 # profit as a % of the money put into this trade
    reason: str                # closed by the strategy's rule / stop loss / still open
    joined: bool = False       # already open on the start date: joined at that day's price


@dataclass
class WhatIf:
    start_money: float
    final_money: float
    curve: pd.Series                       # money at each day's close
    trades: list[MoneyTrade] = field(default_factory=list)

    @property
    def profit(self) -> float:
        return self.final_money - self.start_money

    @property
    def pct(self) -> float:
        return self.profit / self.start_money * 100 if self.start_money else 0.0

    @property
    def wins(self) -> int:
        return sum(1 for t in self.trades if t.profit > 0)

    @property
    def losses(self) -> int:
        return sum(1 for t in self.trades if t.profit <= 0)

    @property
    def biggest_drop(self) -> float:
        """Largest fall from a high point of your money to a later low, in %."""
        if self.curve.empty:
            return 0.0
        v = self.curve.to_numpy()
        peak = np.maximum.accumulate(v)
        return float(((peak - v) / peak).max() * 100)


def follow(res: SimResult, A: dict, start, money: float = 1000.0, share: float = 1.0) -> WhatIf:
    """Follow one strategy on one market from `start` with `money`, using `share` (0-1] per trade."""
    dates, o, c = A["dates"], A["open"], A["close"]
    n = A["n"]
    start = pd.Timestamp(start).tz_localize(None) if pd.Timestamp(start).tzinfo else pd.Timestamp(start)
    b = int(np.searchsorted(dates.to_numpy(), np.datetime64(start.normalize()), side="left"))
    if n == 0 or b >= n:
        return WhatIf(money, money, pd.Series(dtype=float))
    cost = res.market.costs
    eq_close = np.full(n - b, np.nan)
    cash = money
    out: list[MoneyTrade] = []
    cursor = b          # first day whose closing value is not yet written
    for t in res.trades:
        last_i = t.exit_i if not t.is_open else n - 1
        if last_i < b:
            continue
        if t.entry_i < b:
            if t.exit_i < b or (t.exit_i == b and t.reason == "RULE"):
                continue                       # closed at (or before) the start day's open
            ei, entry, joined = b, float(o[b]), True
        else:
            ei, entry, joined = t.entry_i, t.entry_price, False
        # flat days before this trade opens
        if ei > cursor:
            eq_close[cursor - b:ei - b] = cash
        invested = cash * share
        idle = cash - invested
        e_net = cost.entry_net(entry, t.sign)
        # value at each close while open (as if closed at that price, so the curve is continuous)
        for k in range(ei, last_i if not t.is_open else n):
            days = (dates[k] - dates[ei]).days
            r = t.sign * (cost.exit_net(c[k], t.sign) - e_net) / e_net + cost.financing(t.sign, days)
            eq_close[k - b] = idle + invested * (1 + r)
        if t.is_open:
            days = (dates[n - 1] - dates[ei]).days
            r = trade_return(cost, t.sign, entry, c[n - 1], days)
            exit_date, reason, cursor_next = None, "Still open", n
        else:
            days = (dates[t.exit_i] - dates[ei]).days
            r = trade_return(cost, t.sign, entry, t.exit_price, days)
            exit_date = t.exit_date
            reason = "Stop loss" if t.reason == "STOP" else "Strategy rule"
            cursor_next = t.exit_i
        profit = invested * r
        cash = idle + invested * (1 + r)     # the exit day's close already shows the cash result
        out.append(MoneyTrade(t.ticker, res.market.name, t.direction, dates[ei], entry, exit_date, t.exit_price,
                              t.stop, invested, profit, r * 100, reason, joined))
        cursor = cursor_next
    if cursor < n:
        eq_close[cursor - b:] = cash
    curve = pd.Series(eq_close, index=dates[b:])
    curve = curve.ffill().fillna(money)
    final = float(curve.iloc[-1]) if len(curve) else money
    return WhatIf(money, final, curve, out)


def combine(parts: list[WhatIf], money: float) -> WhatIf:
    """Money split equally across several markets: add their curves together."""
    parts = [p for p in parts if not p.curve.empty]
    if not parts:
        return WhatIf(money, money, pd.Series(dtype=float))
    idx = parts[0].curve.index
    for p in parts[1:]:
        idx = idx.union(p.curve.index)
    total = sum(p.curve.reindex(idx).ffill().fillna(p.start_money) for p in parts)
    trades = sorted((t for p in parts for t in p.trades), key=lambda t: t.entry_date)
    start = sum(p.start_money for p in parts)
    return WhatIf(start, float(total.iloc[-1]), total, trades)
