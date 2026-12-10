"""Build the per-bar analysis frame every strategy reads from."""
from __future__ import annotations

import numpy as np
import pandas as pd

from ..analysis.indicators import atr, bollinger, ema, keltner, rsi
from ..analysis.levels import add_levels
from ..analysis.regime import align_htf, compute_htf
from ..analysis.sessions import day_end_mask, in_session, session_open_times


def prepare(entry: pd.DataFrame, htf: pd.DataFrame, market: str, htf_tf: str = "H1",
            day_end_ny: str = "16:45", entry_tf: str | None = None) -> pd.DataFrame:
    """entry_tf should always be given; if not, the bar length is taken as the smallest gap."""
    df = entry.copy()
    df.index.name = "time"
    c = df["close"]
    df["ema20"] = ema(c, 20)
    df["ema50"] = ema(c, 50)
    df["atr"] = atr(df, 14)
    df["rsi"] = rsi(c, 14)
    df["rsi_min5"] = df["rsi"].rolling(5).min()
    df["rsi_max5"] = df["rsi"].rolling(5).max()
    bb = bollinger(c, 20, 2.0)
    kc = keltner(df, 20, 1.5)
    df["bb_u"], df["bb_l"] = bb["upper"], bb["lower"]
    df["kc_u"], df["kc_l"] = kc["upper"], kc["lower"]
    sq = (df["bb_u"] < df["kc_u"]) & (df["bb_l"] > df["kc_l"])
    df["squeeze"] = sq
    # consecutive squeeze bars ending at each bar
    grp = (~sq).cumsum()
    df["squeeze_count"] = sq.groupby(grp).cumsum().astype(int)
    df["vol_avg20"] = df["tick_volume"].rolling(20).mean()
    # 20-bar breakout levels from the PREVIOUS 20 bars (no look-ahead)
    df["dc_hi20"] = df["high"].rolling(20).max().shift(1)
    df["dc_lo20"] = df["low"].rolling(20).min().shift(1)
    rng = (df["high"] - df["low"]).replace(0, np.nan)
    df["body_ratio"] = ((c - df["open"]).abs() / rng).fillna(0)
    df["upper_wick"] = ((df["high"] - df[["open", "close"]].max(axis=1)) / rng).fillna(0)
    df["lower_wick"] = ((df[["open", "close"]].min(axis=1) - df["low"]) / rng).fillna(0)

    df = add_levels(df)
    df["in_session"] = in_session(df.index, market)
    df["session_open"] = session_open_times(df.index, market)
    df["mins_in_session"] = ((df.index - df["session_open"]).dt.total_seconds() / 60).fillna(-1)
    df["day_end"] = day_end_mask(df.index, day_end_ny)

    feats = compute_htf(htf)
    df = align_htf(df, feats, htf_tf, entry_tf)
    return df
