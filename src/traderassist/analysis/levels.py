"""Key price levels: prior-day high/low, Asian range, swing structure, round numbers."""
from __future__ import annotations

import math

import numpy as np
import pandas as pd

from .indicators import swing_points
from .sessions import asian_range_mask, trading_day


def round_step(price: float) -> float:
    """A 'psychological' level spacing of roughly 0.5% of price, snapped to 1/2/2.5/5 x 10^k."""
    if price <= 0:
        return 0.0
    raw = price * 0.005
    k = math.floor(math.log10(raw))
    for m in (1, 2, 2.5, 5, 10):
        if m * 10 ** k >= raw * 0.75:
            return m * 10 ** k
    return 10 ** (k + 1)


def nearest_round(price: float) -> float:
    step = round_step(price)
    return round(price / step) * step if step else price


def add_levels(df: pd.DataFrame) -> pd.DataFrame:
    """Adds level columns known at each bar's close (no look-ahead).

    pdh/pdl: previous trading day's high/low. asia_h/asia_l: today's Asian-session range (only
    complete after the Asian session ends). swing_h/swing_l: most recent confirmed swing points.
    """
    out = df.copy()
    day = trading_day(out.index)
    out["tday"] = day
    daily = out.groupby("tday").agg(dh=("high", "max"), dl=("low", "min"))
    prev = daily.shift(1)
    out["pdh"] = prev["dh"].reindex(day).to_numpy()
    out["pdl"] = prev["dl"].reindex(day).to_numpy()

    asia = asian_range_mask(out.index)
    asia_df = out[asia].copy()
    asia_df["t"] = asia_df.index
    a = asia_df.groupby("tday").agg(ah=("high", "max"), al=("low", "min"), end=("t", "max"))
    out["asia_h"] = a["ah"].reindex(day).to_numpy()
    out["asia_l"] = a["al"].reindex(day).to_numpy()
    # Not known until the Asian session's last bar has closed.
    asia_end = pd.DatetimeIndex(a["end"].reindex(day))   # UTC-aware; NaT if no Asian bars
    not_ready = ~np.asarray(out.index > asia_end)
    out.loc[not_ready, ["asia_h", "asia_l"]] = np.nan

    sh, sl = swing_points(out, 3, 3)
    out["swing_h"] = sh.ffill()
    out["swing_l"] = sl.ffill()
    return out


def levels_at(row: pd.Series) -> dict[str, float]:
    lv = {}
    for k in ("pdh", "pdl", "asia_h", "asia_l", "swing_h", "swing_l"):
        v = row.get(k)
        if v is not None and not pd.isna(v):
            lv[k] = float(v)
    lv["round"] = nearest_round(float(row["close"]))
    return lv


def nearest_level_distance(price: float, levels: dict[str, float], atr_val: float) -> tuple[str, float]:
    """Closest level and its distance in ATRs."""
    if not levels or atr_val <= 0:
        return "", math.inf
    name, lvl = min(levels.items(), key=lambda kv: abs(kv[1] - price))
    return name, abs(lvl - price) / atr_val


def opposing_level(price: float, direction_sign: int, levels: dict[str, float]) -> float | None:
    """The nearest level in the direction of the trade (a likely obstacle for the target)."""
    ahead = [v for v in levels.values() if (v - price) * direction_sign > 0]
    if not ahead:
        return None
    return min(ahead, key=lambda v: abs(v - price))
