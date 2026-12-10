"""Market regime on the higher (bias) timeframe, aligned to the entry timeframe without look-ahead."""
from __future__ import annotations

import numpy as np
import pandas as pd

from ..data import TIMEFRAME_MINUTES
from .indicators import adx, atr, ema, percentile_rank

TREND_UP, TREND_DOWN, RANGE, CHAOTIC, TRANSITION = "trend_up", "trend_down", "range", "chaotic", "transition"


def compute_htf(htf: pd.DataFrame) -> pd.DataFrame:
    out = pd.DataFrame(index=htf.index)
    c = htf["close"]
    out["htf_ema20"] = ema(c, 20)
    out["htf_ema50"] = ema(c, 50)
    out["htf_slope"] = out["htf_ema50"].diff(5)
    a = adx(htf, 14)
    out["htf_adx"] = a["adx"]
    out["htf_atr"] = atr(htf, 14)
    out["htf_atr_pct"] = percentile_rank(out["htf_atr"], 100)
    out["htf_close"] = c
    out["htf_high20"] = htf["high"].rolling(20).max()
    out["htf_low20"] = htf["low"].rolling(20).min()

    up = (out.htf_adx >= 23) & (out.htf_ema20 > out.htf_ema50) & (c > out.htf_ema50) & (out.htf_slope > 0)
    dn = (out.htf_adx >= 23) & (out.htf_ema20 < out.htf_ema50) & (c < out.htf_ema50) & (out.htf_slope < 0)
    regime = np.where(out.htf_atr_pct >= 95, CHAOTIC,
                      np.where(up, TREND_UP, np.where(dn, TREND_DOWN,
                               np.where(out.htf_adx < 18, RANGE, TRANSITION))))
    out["regime"] = regime
    out.loc[out.htf_adx.isna(), "regime"] = TRANSITION
    bias = np.where((c > out.htf_ema50) & (out.htf_ema20 > out.htf_ema50), 1,
                    np.where((c < out.htf_ema50) & (out.htf_ema20 < out.htf_ema50), -1, 0))
    out["htf_bias"] = bias
    return out


def align_htf(entry: pd.DataFrame, htf_feats: pd.DataFrame, htf_tf: str,
              entry_tf: str | None = None) -> pd.DataFrame:
    """Attach the most recent COMPLETED higher-timeframe bar's features to each entry bar.

    An entry bar is evaluated at its close, so an HTF bar is usable once its close time is at or
    before the entry bar's close time.
    """
    ht = htf_feats.copy()
    ht["avail"] = ht.index + pd.Timedelta(minutes=TIMEFRAME_MINUTES[htf_tf])
    ht = ht.reset_index(drop=True).sort_values("avail")
    e = entry.copy()
    # The entry bar length must NEVER be guessed from the first gap in the data: a weekend gap or
    # old daily-only history would make it look days long and leak future higher-timeframe data.
    if entry_tf is not None:
        entry_minutes = TIMEFRAME_MINUTES[entry_tf]
    else:
        gaps = pd.Series(e.index).diff().dropna().dt.total_seconds() / 60
        entry_minutes = int(gaps.min()) if len(gaps) else 15   # smallest gap = the bar length
    e["eval_time"] = e.index + pd.Timedelta(minutes=entry_minutes)
    merged = pd.merge_asof(e.reset_index().sort_values("eval_time"), ht, left_on="eval_time",
                           right_on="avail", direction="backward")
    merged = merged.set_index("time").drop(columns=["avail", "eval_time"])
    merged.index = entry.index
    return merged
