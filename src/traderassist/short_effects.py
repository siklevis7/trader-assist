"""Tests of three published short-horizon effects on index CFDs, net of trading costs.

1. Intraday momentum (Gao, Han, Li & Zhou, JFE 2018): the return from the previous 16:00 close to
   10:00 New York time predicts the direction of the final part of the session.
2. Pre-FOMC drift (Lucca & Moench, JF 2015): stocks tend to rise in the ~24 hours before scheduled
   Federal Reserve policy announcements (14:00 New York time).
3. Turn of the month (Ariel 1987; Lakonishok & Smidt 1988): returns cluster from the last trading
   day of a month through the first three trading days of the next.

Prices are bid bars: a round trip costs one spread, plus extra slippage on each side.
Returns are fractions of price (0.001 = 0.1% = 10 basis points).
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
import pandas as pd

from .analysis.sessions import NEW_YORK, trading_day
from .swing import SwapCost

FOMC_DATES = [  # scheduled statement days, federalreserve.gov (unscheduled/emergency excluded)
    "2017-02-01", "2017-03-15", "2017-05-03", "2017-06-14", "2017-07-26", "2017-09-20", "2017-11-01", "2017-12-13",
    "2018-01-31", "2018-03-21", "2018-05-02", "2018-06-13", "2018-08-01", "2018-09-26", "2018-11-08", "2018-12-19",
    "2019-01-30", "2019-03-20", "2019-05-01", "2019-06-19", "2019-07-31", "2019-09-18", "2019-10-30", "2019-12-11",
    "2020-01-29", "2020-04-29", "2020-06-10", "2020-07-29", "2020-09-16", "2020-11-05", "2020-12-16",
    "2021-01-27", "2021-03-17", "2021-04-28", "2021-06-16", "2021-07-28", "2021-09-22", "2021-11-03", "2021-12-15",
    "2022-01-26", "2022-03-16", "2022-05-04", "2022-06-15", "2022-07-27", "2022-09-21", "2022-11-02", "2022-12-14",
    "2023-02-01", "2023-03-22", "2023-05-03", "2023-06-14", "2023-07-26", "2023-09-20", "2023-11-01", "2023-12-13",
    "2024-01-31", "2024-03-20", "2024-05-01", "2024-06-12", "2024-07-31", "2024-09-18", "2024-11-07", "2024-12-18",
    "2025-01-29", "2025-03-19", "2025-05-07", "2025-06-18", "2025-07-30", "2025-09-17", "2025-10-29", "2025-12-10",
    "2026-01-28", "2026-03-18", "2026-04-29", "2026-06-17", "2026-07-29", "2026-09-16", "2026-10-28", "2026-12-09",
]


@dataclass(frozen=True)
class Costs:
    spread: float              # price units, charged once per round trip
    slip: float                # price units, charged on entry and on exit
    frac_spread: float = 0.0   # OR a fraction of price (for data without broker spreads)
    frac_slip: float = 0.0

    def round_trip(self, price: float = 0.0) -> float:
        """Total round-trip cost in price units at the given price."""
        return self.spread + 2 * self.slip + (self.frac_spread + 2 * self.frac_slip) * price


def _pick(g: pd.DataFrame, candidates: tuple[int, ...]):
    """First bar time (HHMM, New York) present in the day. Exchange data such as US stocks has hourly
    bars on a :30 grid (9:30, 10:30...), so both grids are accepted."""
    for c in candidates:
        if c in g.index:
            return c
    return None


def _ny(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    ny = out.index.tz_convert(NEW_YORK)
    out["ny_date"] = ny.normalize().tz_localize(None)
    out["ny_hm"] = ny.hour * 100 + ny.minute
    return out


def intraday_momentum(bars: pd.DataFrame, costs: Costs, minutes: int) -> pd.DataFrame:
    """minutes=60: H1 bars, trade 15:00-16:00. minutes=15: M15 bars, trade 15:30-16:00.

    Signal = sign of (price at 10:00 today / price at 16:00 yesterday - 1), known at 10:00.
    """
    d = _ny(bars)
    # (entry bar, bar whose close is ~16:00, bar whose close is ~10:00), on :00 or :30 grids
    if minutes == 60:
        entry_c, close_c, sig_c = (1500, 1530), (1500, 1530), (900, 930)
    else:
        entry_c, close_c, sig_c = (1530,), (1545,), (945,)
    by_day = {k: g.set_index("ny_hm") for k, g in d.groupby("ny_date")}
    days = sorted(by_day)
    rows = []
    for prev, day in zip(days, days[1:]):
        g, gp = by_day[day], by_day[prev]
        if day.weekday() >= 5:
            continue
        pc, sb, eb, cb = _pick(gp, close_c), _pick(g, sig_c), _pick(g, entry_c), _pick(g, close_c)
        if None in (pc, sb, eb, cb):
            continue
        prev_close = gp.loc[pc, "close"]
        r1 = g.loc[sb, "close"] / prev_close - 1
        if r1 == 0 or not np.isfinite(r1):
            continue
        sign = 1 if r1 > 0 else -1
        entry = g.loc[eb, "open"]
        exit_ = g.loc[cb, "close"]
        gross = sign * (exit_ - entry) / entry
        rows.append((day, sign, gross, gross - costs.round_trip(entry) / entry))
    return pd.DataFrame(rows, columns=["date", "sign", "gross", "net"])


def pre_fomc(h1: pd.DataFrame, costs: Costs, swap: SwapCost, dates=FOMC_DATES) -> pd.DataFrame:
    """Buy at 14:00 NY the trading day before each decision, sell at 13:00 NY on decision day."""
    d = _ny(h1)
    by_day = {k: g.set_index("ny_hm") for k, g in d.groupby("ny_date")}
    days = sorted(by_day)
    rows = []
    for ds in dates:
        day = pd.Timestamp(ds)
        if day not in by_day:
            continue
        i = days.index(day)
        if i == 0:
            continue
        prev = days[i - 1]
        g, gp = by_day[day], by_day[prev]
        eb, xb = _pick(gp, (1400, 1430)), _pick(g, (1300, 1330))   # both before the 14:00 decision
        if eb is None or xb is None:
            continue
        entry, exit_ = gp.loc[eb, "open"], g.loc[xb, "open"]
        gross = (exit_ - entry) / entry
        nights = 3 if prev.weekday() == swap.triple_weekday else 1
        swap_ret = swap.per_night(1, entry) * nights / entry
        rows.append((day, gross, gross - costs.round_trip(entry) / entry + swap_ret))
    return pd.DataFrame(rows, columns=["date", "gross", "net"])


def turn_of_month(d1: pd.DataFrame, costs: Costs, swap: SwapCost) -> pd.DataFrame:
    """Buy at the open of the month's last trading day, sell at the close of the 3rd trading day
    of the next month. Daily bars; dates are the broker trading date."""
    d = d1.copy()
    td = pd.DatetimeIndex(trading_day(d.index))
    d["tday"] = td
    d["month"] = td.to_period("M")
    d["wd"] = np.asarray(td.day_of_week)
    months = d.groupby("month")
    keys = list(months.groups)
    rows = []
    for m, nxt in zip(keys, keys[1:]):
        if nxt != m + 1:
            continue
        g, gn = months.get_group(m), months.get_group(nxt)
        if len(gn) < 3 or len(g) < 5:
            continue
        entry_bar, exit_bar = g.iloc[-1], gn.iloc[2]
        held = pd.concat([g.iloc[-1:], gn.iloc[:2]])          # nights after each of these bars
        swap_px = sum(swap.per_night(1, row.close) * (3 if row.wd == swap.triple_weekday else 1)
                      for row in held.itertuples())
        entry, exit_ = entry_bar.open, exit_bar.close
        gross = (exit_ - entry) / entry
        rows.append((g.index[-1], gross, gross - costs.round_trip(entry) / entry + swap_px / entry))
    return pd.DataFrame(rows, columns=["date", "gross", "net"])


def summarize(r: pd.Series) -> dict:
    n = len(r)
    if n < 2:
        return {"n": n, "mean_bps": float(r.mean() * 1e4) if n else 0.0, "t": 0.0, "win": 0.0}
    sd = r.std(ddof=1)
    return {"n": n, "mean_bps": float(r.mean() * 1e4), "t": float(r.mean() / sd * math.sqrt(n)) if sd else 0.0,
            "win": float((r > 0).mean() * 100)}
