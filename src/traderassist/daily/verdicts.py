"""'Which strategies work?' - every strategy on every market, judged honestly over three periods.

The verdict pools all markets but counts each WEEK once (markets move together, so trades from many
markets in the same week are not independent evidence). See tracker/report.pooled_stats.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from ..tracker.report import pooled_stats
from ..tracker.scenarios import FORWARD_START, MIN_TRADES
from .strategies import STRATEGIES

RECENT_YEARS = 10
PERIODS = {
    "forward": ("Since tracking began", FORWARD_START.tz_convert(None)),
    "recent": (f"Last {RECENT_YEARS} years", FORWARD_START.tz_convert(None) - pd.DateOffset(years=RECENT_YEARS)),
    "all": ("All history", pd.Timestamp("1900-01-01")),
}
VERDICT_TEXT = {
    "holding_up": ("Has made money", "Made money on average, and by a margin that is unlikely to be just luck."),
    "promising": ("Maybe", "Made money on average, but not by enough to rule out luck yet."),
    "not_proven": ("Can't tell", "Made a little money on average, but no more than luck could explain."),
    "losing": ("Has lost money", "Lost money on average after trading costs."),
    "too_few": ("Not enough trades yet", f"Needs at least {MIN_TRADES} trades spread over 8+ weeks before it can be judged."),
}
CHANCE_RATE = 0.023


@dataclass
class Verdict:
    key: str
    name: str
    trades: int
    avg_pct: float           # average result per trade, % after costs
    win_pct: float
    t: float
    status: str
    markets_up: int          # markets where following it made money overall
    markets: int
    beat_hold: int           # markets where it beat simply buying and holding
    hold_markets: int


@dataclass
class Report:
    period: str
    verdicts: list[Verdict] = field(default_factory=list)
    combos_judged: int = 0
    combos_good: int = 0

    @property
    def luck_expected(self) -> float:
        return self.combos_judged * CHANCE_RATE


def hold_growth(prices: pd.DataFrame | None, start) -> float | None:
    """Growth from buying at the first open on/after `start` and holding to the last close (no fees)."""
    if prices is None:
        return None
    idx = pd.DatetimeIndex(prices.index)
    idx = idx.tz_convert(None) if idx.tz is not None else idx
    sub = prices[(idx >= start)]
    if len(sub) < 2:
        return None
    return float(sub["close"].iloc[-1] / sub["open"].iloc[0])


def judge(summaries: dict[str, dict], period: str) -> Report:
    """summaries: {ticker: {"trades": {strategy_key: (entry_dates, returns)}, "hold": {period: growth}}}
    as produced by engine.summarize_market (closed trades only)."""
    start = np.datetime64(PERIODS[period][1])
    rep = Report(period)
    for s in STRATEGIES:
        if s.benchmark:
            continue
        frames, up, mk, beat, hold_n = [], 0, 0, 0, 0
        for tk, summ in summaries.items():
            got = summ.get("trades", {}).get(s.key)
            if got is None:
                continue
            dates, rets = got
            keep = dates >= start
            if not keep.any():
                continue
            d, r = dates[keep], rets[keep]
            frames.append(pd.DataFrame({"time": d, "r": r * 100}))
            mk += 1
            growth = float(np.prod(1 + r))
            up += growth > 1
            hold = summ.get("hold", {}).get(period)
            if hold is not None:
                hold_n += 1
                beat += growth > hold
            if len(r) >= MIN_TRADES:
                rep.combos_judged += 1
                sd = r.std(ddof=1)
                if r.mean() > 0 and sd > 0 and r.mean() / sd * math.sqrt(len(r)) >= 2:
                    rep.combos_good += 1
        st = pooled_stats(frames)
        rep.verdicts.append(Verdict(s.key, s.name, st["n"], st["avg"], st["win"], st["t"], st["status"],
                                    up, mk, beat, hold_n))
    rep.verdicts.sort(key=lambda v: (v.status == "too_few", -v.t))
    return rep
