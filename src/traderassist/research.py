"""Strategy research harness.

Flexible trade simulator + extra strategy families, used to search for setups that survive costs.
Discipline: candidates are chosen on a development period only and confirmed once on a later,
untouched holdout period.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, replace

import numpy as np
import pandas as pd

from .analysis.indicators import atr, ema, rsi
from .analysis.sessions import NEW_YORK
from .models import Direction, SymbolSpec
from .strategies.library import ALL_STRATEGIES, Bar, frame_arrays


@dataclass(frozen=True)
class ExitCfg:
    name: str
    rr: float | None = 2.0            # fixed target in R (None = no target)
    partial_at_r: float | None = None  # take partial profit at this R
    partial_frac: float = 0.5
    be_after_partial: bool = False
    trail_after_r: float | None = None
    trail_atr: float = 1.5
    day_end: bool = True               # close at the day-end time (day trading)
    max_hold_bars: int | None = None
    exit_on_ema5: bool = False         # mean-reversion exit: close crosses back over EMA5


EXITS = {
    "E0_current": ExitCfg("E0_current", rr=2.0, partial_at_r=1.0, be_after_partial=True,
                          trail_after_r=1.5, trail_atr=1.5),
    "E1_fixed2R": ExitCfg("E1_fixed2R", rr=2.0),
    "E2_fixed1.5R": ExitCfg("E2_fixed1.5R", rr=1.5),
    "E3_fixed3R": ExitCfg("E3_fixed3R", rr=3.0),
    "E4_trail": ExitCfg("E4_trail", rr=None, trail_after_r=1.0, trail_atr=2.0),
    "E5_partial_noBE": ExitCfg("E5_partial_noBE", rr=2.0, partial_at_r=1.0),
    # mean reversion: exit when price snaps back over the 5-period EMA
    "M1_ema5_intraday": ExitCfg("M1_ema5_intraday", rr=None, exit_on_ema5=True),
    "M2_ema5_swing": ExitCfg("M2_ema5_swing", rr=None, exit_on_ema5=True, day_end=False,
                             max_hold_bars=40),
    # trend following held overnight (swing), wide trailing stop
    "S1_trail_swing": ExitCfg("S1_trail_swing", rr=None, trail_after_r=0.0, trail_atr=3.0,
                              day_end=False, max_hold_bars=120),
}

# Pre-declared test grid: which exits each strategy family is tried with.
GRID = {
    "trend_pullback": ["E0_current", "E1_fixed2R", "E2_fixed1.5R", "E3_fixed3R", "E4_trail", "E5_partial_noBE"],
    "opening_range_breakout": ["E0_current", "E1_fixed2R", "E2_fixed1.5R", "E3_fixed3R", "E4_trail", "E5_partial_noBE"],
    "level_sweep_reversal": ["E0_current", "E1_fixed2R", "E2_fixed1.5R", "E3_fixed3R", "E4_trail", "E5_partial_noBE"],
    "squeeze_breakout": ["E0_current", "E1_fixed2R", "E2_fixed1.5R", "E3_fixed3R", "E4_trail", "E5_partial_noBE"],
    "donchian_trend": ["E1_fixed2R", "E3_fixed3R", "E4_trail", "S1_trail_swing"],
    "rsi2_dip": ["M1_ema5_intraday", "M2_ema5_swing"],
}
TIMEFRAMES = [("M15", "H1"), ("H1", "H4")]


def add_extra_indicators(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    c = df["close"]
    df["ema5"] = ema(c, 5)
    df["ema200"] = ema(c, 200)
    df["rsi2"] = rsi(c, 2)
    df["dc_hi20"] = df["high"].rolling(20).max().shift(1)
    df["dc_lo20"] = df["low"].rolling(20).min().shift(1)
    df["dc_hi55"] = df["high"].rolling(55).max().shift(1)
    df["dc_lo55"] = df["low"].rolling(55).min().shift(1)
    return df


# --------------------------------------------------------------------- new strategy families
def donchian_trend(b: Bar):
    """Break of the 20-bar high/low in the direction of the higher-timeframe trend."""
    if b.htf_bias == 1 and b.close > b.dc_hi20 and b.at("close", -1) <= b.at("dc_hi20", -1):
        return Direction.BUY, b.close - 2.0 * b.atr
    if b.htf_bias == -1 and b.close < b.dc_lo20 and b.at("close", -1) >= b.at("dc_lo20", -1):
        return Direction.SELL, b.close + 2.0 * b.atr
    return None


def rsi2_dip(b: Bar):
    """Short-term mean reversion: buy a sharp dip inside an uptrend (mirror for downtrends)."""
    if not (math.isfinite(b.ema200) and math.isfinite(b.rsi2)):
        return None
    if b.close > b.ema200 and b.htf_bias >= 0 and b.rsi2 < 10:
        return Direction.BUY, b.close - 2.5 * b.atr
    if b.close < b.ema200 and b.htf_bias <= 0 and b.rsi2 > 90:
        return Direction.SELL, b.close + 2.5 * b.atr
    return None


def _wrap_library(name):
    fn = ALL_STRATEGIES[name]

    def strat(b: Bar, market: str = ""):
        s = fn(b, market, 2.0)
        return None if s is None else (s.direction, s.stop)
    return strat


STRATEGIES = {
    "trend_pullback": (_wrap_library("trend_pullback"), True),
    "opening_range_breakout": (_wrap_library("opening_range_breakout"), True),
    "level_sweep_reversal": (_wrap_library("level_sweep_reversal"), True),
    "squeeze_breakout": (_wrap_library("squeeze_breakout"), True),
    "donchian_trend": (lambda b, m="": donchian_trend(b), False),
    "rsi2_dip": (lambda b, m="": rsi2_dip(b), False),
}
# second flag: True = only during the market's active session window


# --------------------------------------------------------------------- simulation
def simulate(A: dict, i: int, d: Direction, stop: float, cfg: ExitCfg, spec: SymbolSpec,
             extra_slip_pts: float) -> tuple[float, int, str] | None:
    """Returns (net R, exit bar index, reason). Entry at next bar open; stop checked first."""
    n = len(A["open"])
    j = i + 1
    if j >= n:
        return None
    o, h, l, c = A["open"], A["high"], A["low"], A["close"]
    sp, at, de, e5 = A["spread"], A["atr"], A["day_end"], A.get("ema5")
    pt = spec.point
    sign = d.sign
    slip = extra_slip_pts * pt
    entry = o[j] + (sp[j] * pt if d is Direction.BUY else 0.0) + sign * slip
    risk = (entry - stop) * sign
    if not (risk > 0) or risk > 4 * at[i] or risk < 0.3 * at[i]:
        return None
    target = entry + sign * cfg.rr * risk if cfg.rr else None
    vol, realized, sl, partial = 1.0, 0.0, stop, False
    reason, k = "END", n - 1

    def px_exit(bid, kk):
        return bid if d is Direction.BUY else bid + sp[kk] * pt

    for k in range(j, n):
        if k > j and ((cfg.day_end and de[k]) or (cfg.max_hold_bars and k - j >= cfg.max_hold_bars)):
            realized += vol * ((px_exit(o[k], k) - sign * slip) - entry) * sign / risk
            return realized, k, "TIME"
        lo, hi = px_exit(l[k], k), px_exit(h[k], k)
        adverse, favor = (lo, hi) if d is Direction.BUY else (hi, lo)
        if (adverse - sl) * sign <= 0:
            realized += vol * ((sl - sign * slip) - entry) * sign / risk
            return realized, k, "SL"
        if target is not None and (favor - target) * sign >= 0:
            realized += vol * (target - entry) * sign / risk
            return realized, k, "TP"
        if cfg.partial_at_r and not partial and (favor - (entry + sign * cfg.partial_at_r * risk)) * sign >= 0:
            realized += cfg.partial_frac * cfg.partial_at_r
            vol -= cfg.partial_frac
            partial = True
            if cfg.be_after_partial:
                sl = entry
                if (adverse - sl) * sign <= 0:
                    return realized, k, "BE"
        if cfg.exit_on_ema5 and e5 is not None and (c[k] - e5[k]) * sign > 0 and k > j:
            realized += vol * ((px_exit(c[k], k) - sign * slip) - entry) * sign / risk
            return realized, k, "EMA5"
        if cfg.trail_after_r is not None and (c[k] - entry) * sign >= cfg.trail_after_r * risk:
            new_sl = c[k] - sign * cfg.trail_atr * at[k]
            if (new_sl - sl) * sign > 0:
                sl = new_sl
    realized += vol * (px_exit(c[n - 1], n - 1) - entry) * sign / risk
    return realized, n - 1, reason


def run(frame: pd.DataFrame, market: str, spec: SymbolSpec, strategy: str, cfg: ExitCfg,
        extra_slip_frac: float = 0.25) -> pd.DataFrame:
    """All trades of one strategy/exit on one market, one position at a time."""
    fn, session_only = STRATEGIES[strategy]
    A = frame_arrays(frame, spec.point)
    med_spread = float(np.nanmedian(frame["spread"])) if len(frame) else 0.0
    slip_pts = extra_slip_frac * med_spread
    ok = np.isfinite(A["atr"]) & np.isfinite(A["ema50"])
    rows = []
    busy = -1
    for i in range(200, len(frame) - 1):
        if i <= busy or not ok[i]:
            continue
        if session_only and (not A["in_session"][i] or A["day_end"][i]):
            continue
        if not session_only and A["day_end"][i] and cfg.day_end:
            continue
        if not isinstance(A["regime"][i], str):
            continue
        sig = fn(Bar(A, i), market)
        if sig is None:
            continue
        d, stop = sig
        res = simulate(A, i, d, stop, cfg, spec, slip_pts)
        if res is None:
            continue
        r, k, why = res
        rows.append((frame.index[i], frame.index[k], d.value, r, why))
        busy = k
    return pd.DataFrame(rows, columns=["signal_time", "exit_time", "direction", "r", "reason"])


def stats(r: pd.Series) -> dict:
    n = len(r)
    if n == 0:
        return {"n": 0, "avg_r": 0.0, "pf": 0.0, "t": 0.0, "win": 0.0, "total_r": 0.0}
    wins, losses = r[r > 0].sum(), -r[r < 0].sum()
    sd = r.std(ddof=1) if n > 1 else 0.0
    return {"n": n, "avg_r": float(r.mean()), "pf": float(wins / losses) if losses > 0 else math.inf,
            "t": float(r.mean() / sd * math.sqrt(n)) if sd > 0 else 0.0,
            "win": float((r > 0).mean() * 100), "total_r": float(r.sum())}
