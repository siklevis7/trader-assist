"""Swing-trading research on daily bars, with spreads, slippage and overnight swap fees.

All signals are computed from completed daily bars and filled at the NEXT day's open. Exits decided
on a close are also filled at the next open; protective stops fill at the stop price, or at the open
if the market gaps through it.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
import pandas as pd

from .analysis.indicators import atr, ema
from .analysis.sessions import trading_day


@dataclass(frozen=True)
class SwapCost:
    """Overnight financing as a FRACTION OF PRICE per night (negative = you pay).

    Brokers quote swaps in points or money per lot at today's price level. Charging that fixed
    amount in years when the price was far lower would overstate the cost enormously, so the
    swap is converted to a fraction of today's price and applied to each day's own price.
    """
    long_frac: float
    short_frac: float
    triple_weekday: int = 2     # Python weekday (Mon=0); MT5 reports 3 = Wednesday

    @classmethod
    def from_mt5(cls, swap_long: float, swap_short: float, swap_mode: int, point: float,
                 tick_size: float, tick_value: float, contract_size: float, price: float,
                 rollover3days: int) -> "SwapCost":
        """Convert MT5 swap settings to price units. Unsupported modes are treated as a cost of
        0.01% of price per night (never as a credit)."""
        if swap_mode == 1:          # SYMBOL_SWAP_MODE_POINTS
            lp, sp = swap_long * point, swap_short * point
        elif swap_mode in (2, 3, 4):  # money per lot (base / margin / deposit currency)
            per_price_unit = tick_value / tick_size if tick_size else 0   # money per 1.0 price move per lot
            lp = swap_long / per_price_unit if per_price_unit else 0.0
            sp = swap_short / per_price_unit if per_price_unit else 0.0
        elif swap_mode in (5, 6):   # annual interest % of price
            lp, sp = price * swap_long / 100 / 360, price * swap_short / 100 / 360
        else:
            lp = sp = -abs(price) * 0.0001
        # MT5: 0=Sunday ... 3=Wednesday; Python: Monday=0. Values outside 0-6 (e.g. 7 for crypto,
        # which trades every day) mean there is no triple-swap day.
        triple = (rollover3days - 1) % 7 if 0 <= rollover3days <= 6 else -1
        p = abs(price) if price else 1.0
        return cls(lp / p, sp / p, triple)

    def per_night(self, sign: int, price: float) -> float:
        """Swap for one night as a price move, at the given price level."""
        return (self.long_frac if sign > 0 else self.short_frac) * price


# ----------------------------------------------------------------------------- signals
def add_daily_indicators(df: pd.DataFrame) -> pd.DataFrame:
    d = df.copy()
    c = d["close"]
    d["atr20"] = atr(d, 20)
    for n in (10, 20, 55):
        d[f"hi{n}"] = d["high"].rolling(n).max().shift(1)    # previous n days only
        d[f"lo{n}"] = d["low"].rolling(n).min().shift(1)
    d["ema50"] = ema(c, 50)
    d["ema200"] = ema(c, 200)
    d["ret252"] = c / c.shift(252) - 1
    # Broker trading date (rolls at 17:00 New York = server midnight). A D1 bar's UTC timestamp
    # falls on the previous calendar day, so weekday/month must come from this, not the index.
    tday = pd.DatetimeIndex(trading_day(d.index)) if d.index.tz is not None else d.index
    d["weekday"] = np.asarray(tday.day_of_week)
    d["month"] = tday.to_period("M")
    return d


RULES = {
    # name: (description, initial stop in ATRs)
    "turtle_55_20": ("55-day breakout, exit on 20-day reverse breakout", 2.0),
    "turtle_20_10": ("20-day breakout, exit on 10-day reverse breakout", 2.0),
    "ma_50_200": ("50/200-day EMA crossover, exit on cross back", 3.0),
    "tsmom_12m": ("12-month momentum, re-checked at each month end", 3.0),
}


def entry_signal(rule: str, A: dict, i: int) -> int:
    """+1 buy / -1 sell / 0 none, using bars up to and including i."""
    c = A["close"]
    if rule in ("turtle_55_20", "turtle_20_10"):
        n = 55 if rule == "turtle_55_20" else 20
        hi, lo = A[f"hi{n}"], A[f"lo{n}"]
        if c[i] > hi[i] and c[i - 1] <= hi[i - 1]:
            return 1
        if c[i] < lo[i] and c[i - 1] >= lo[i - 1]:
            return -1
        return 0
    if rule == "ma_50_200":
        f, s = A["ema50"], A["ema200"]
        if f[i] > s[i] and f[i - 1] <= s[i - 1]:
            return 1
        if f[i] < s[i] and f[i - 1] >= s[i - 1]:
            return -1
        return 0
    if rule == "tsmom_12m":
        if i + 1 < len(c) and A["month"][i + 1] == A["month"][i]:
            return 0                       # only at the last bar of a month
        r = A["ret252"][i]
        return 0 if not np.isfinite(r) else (1 if r > 0 else -1)
    raise KeyError(rule)


def exit_signal(rule: str, A: dict, k: int, sign: int) -> bool:
    """Exit decided on the close of bar k (filled at the next open)."""
    c = A["close"]
    if rule in ("turtle_55_20", "turtle_20_10"):
        n = 20 if rule == "turtle_55_20" else 10
        return c[k] < A[f"lo{n}"][k] if sign > 0 else c[k] > A[f"hi{n}"][k]
    if rule == "ma_50_200":
        return (A["ema50"][k] < A["ema200"][k]) if sign > 0 else (A["ema50"][k] > A["ema200"][k])
    if rule == "tsmom_12m":
        last_of_month = k + 1 >= len(c) or A["month"][k + 1] != A["month"][k]
        r = A["ret252"][k]
        return bool(last_of_month and np.isfinite(r) and (r > 0) != (sign > 0))
    raise KeyError(rule)


# ----------------------------------------------------------------------------- simulation
def run_rule(df: pd.DataFrame, rule: str, point: float, swap: SwapCost,
             slip_frac: float = 0.25, start: int = 260) -> pd.DataFrame:
    """One position at a time per market. Returns trades with R after all costs."""
    A = {k: df[k].to_numpy() for k in df.columns if k != "month"}
    A["month"] = df["month"].to_numpy()
    idx = df.index
    n = len(df)
    o, h, l, c, spr, at = A["open"], A["high"], A["low"], A["close"], A["spread"], A["atr20"]
    med_spread = float(np.nanmedian(spr)) * point
    slip = slip_frac * med_spread
    stop_atr = RULES[rule][1]
    wd = A["weekday"]
    rows = []
    i = start
    while i < n - 1:
        if not np.isfinite(at[i]) or at[i] <= 0:
            i += 1
            continue
        sign = entry_signal(rule, A, i)
        if sign == 0:
            i += 1
            continue
        j = i + 1
        entry = o[j] + (spr[j] * point if sign > 0 else 0.0) + sign * slip
        stop = c[i] - sign * stop_atr * at[i]
        risk = (entry - stop) * sign
        if risk <= 0:
            i += 1
            continue
        swap_total = 0.0
        exit_px, exit_k, reason = None, n - 1, "END"
        k = j
        while k < n:
            ask_adj = spr[k] * point if sign < 0 else 0.0   # sells close at the ask
            lo, hi = l[k] + ask_adj, h[k] + ask_adj
            adverse = lo if sign > 0 else hi
            if (adverse - stop) * sign <= 0:
                op = o[k] + ask_adj
                fill = op if (op - stop) * sign < 0 else stop   # gap through the stop
                exit_px, exit_k, reason = fill - sign * slip, k, "STOP"
                break
            if exit_signal(rule, A, k, sign) and k + 1 < n:
                exit_px = o[k + 1] + (spr[k + 1] * point if sign < 0 else 0.0) - sign * slip
                exit_k, reason = k + 1, "EXIT"
                # swap for the night between k and k+1
                swap_total += swap.per_night(sign, c[k]) * (3 if wd[k] == swap.triple_weekday else 1)
                break
            # held overnight after bar k
            if k + 1 < n:
                swap_total += swap.per_night(sign, c[k]) * (3 if wd[k] == swap.triple_weekday else 1)
            k += 1
        if exit_px is None:
            exit_px = c[n - 1] + (spr[n - 1] * point if sign < 0 else 0.0)
        r_price = (exit_px - entry) * sign / risk
        r_swap = swap_total / risk
        rows.append((idx[i], idx[exit_k], "BUY" if sign > 0 else "SELL", r_price + r_swap, r_swap,
                     reason, exit_k - j))
        i = max(exit_k, i + 1)    # flat after exit; next entry can be signalled on the exit bar
    return pd.DataFrame(rows, columns=["signal_time", "exit_time", "direction", "r", "r_swap",
                                       "reason", "days"])


def stats(r: pd.Series) -> dict:
    n = len(r)
    if n == 0:
        return {"n": 0, "avg_r": 0.0, "pf": 0.0, "t": 0.0, "win": 0.0, "total_r": 0.0}
    wins, losses = r[r > 0].sum(), -r[r < 0].sum()
    sd = r.std(ddof=1) if n > 1 else 0.0
    return {"n": n, "avg_r": float(r.mean()), "pf": float(wins / losses) if losses > 0 else math.inf,
            "t": float(r.mean() / sd * math.sqrt(n)) if sd > 0 else 0.0,
            "win": float((r > 0).mean() * 100), "total_r": float(r.sum())}


def portfolio(trades: pd.DataFrame, risk_pct: float = 0.5) -> dict:
    """Equity curve booking each trade's R at its exit, risk_pct of current equity per trade."""
    t = trades.sort_values("exit_time")
    eq, peak, mdd = 1.0, 1.0, 0.0
    curve = []
    for r, ts in zip(t["r"], t["exit_time"]):
        eq *= 1 + risk_pct / 100 * r
        peak = max(peak, eq)
        mdd = max(mdd, 1 - eq / peak)
        curve.append((ts, eq))
    yrs = t.groupby(t.exit_time.dt.year)["r"].sum()
    span_years = max((t.exit_time.max() - t.signal_time.min()).days / 365.25, 1e-9) if len(t) else 1
    return {"return_pct": (eq - 1) * 100, "cagr_pct": (eq ** (1 / span_years) - 1) * 100 if eq > 0 else -100,
            "max_dd_pct": mdd * 100, "years_pos": int((yrs > 0).sum()), "years": len(yrs),
            "yearly_r": {int(k): round(v, 1) for k, v in yrs.items()}}
