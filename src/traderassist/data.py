"""Price-data helpers: server-time conversion, timeframes, CSV loading, synthetic data for tests."""
from __future__ import annotations

from datetime import timedelta
from pathlib import Path

import numpy as np
import pandas as pd

TIMEFRAME_MINUTES = {"M1": 1, "M5": 5, "M15": 15, "M30": 30, "H1": 60, "H4": 240, "D1": 1440}

RATE_COLUMNS = ["open", "high", "low", "close", "tick_volume", "spread"]


def server_to_utc(server_times: pd.Series, mode: str = "ny_plus_7",
                  fixed_offset_hours: float = 0.0) -> pd.DatetimeIndex:
    """Convert naive broker-server timestamps to UTC.

    Most MT5 brokers (HFM included) run server time at New York time + 7 hours, i.e. GMT+2 in
    winter and GMT+3 in summer, so the trading day rolls over at the New York close. "ny_plus_7"
    handles the daylight-saving switches correctly across history. "fixed" uses a constant offset.
    """
    st = pd.to_datetime(server_times)
    if mode == "fixed":
        return pd.DatetimeIndex(st - pd.Timedelta(hours=fixed_offset_hours)).tz_localize("UTC")
    ny_local = pd.DatetimeIndex(st - pd.Timedelta(hours=7))
    ambiguous = np.zeros(len(ny_local), dtype=bool)
    aware = ny_local.tz_localize("America/New_York", ambiguous=ambiguous,
                                 nonexistent="shift_forward")
    return aware.tz_convert("UTC")


def rates_to_frame(raw, mode: str = "ny_plus_7", fixed_offset_hours: float = 0.0) -> pd.DataFrame:
    """Turn an MT5 rates array (or similar records) into a UTC-indexed OHLC DataFrame."""
    df = pd.DataFrame(raw)
    if df.empty:
        return pd.DataFrame(columns=RATE_COLUMNS, index=pd.DatetimeIndex([], tz="UTC", name="time"))
    times = pd.to_datetime(df["time"], unit="s")
    df.index = server_to_utc(times, mode, fixed_offset_hours)
    df.index.name = "time"
    if "spread" not in df:
        df["spread"] = 0
    if "tick_volume" not in df:
        df["tick_volume"] = 0
    df = df[RATE_COLUMNS].astype(float)
    return df[~df.index.duplicated(keep="last")].sort_index()


def resample(df: pd.DataFrame, timeframe: str) -> pd.DataFrame:
    """Aggregate OHLC bars to a higher timeframe."""
    rule = f"{TIMEFRAME_MINUTES[timeframe]}min"
    out = df.resample(rule, label="left", closed="left").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last",
         "tick_volume": "sum", "spread": "mean"})
    return out.dropna(subset=["open"])


def load_csv(path: str | Path) -> pd.DataFrame:
    """Load OHLC data exported from MT5 (tab or comma separated) with UTC timestamps."""
    df = pd.read_csv(path, sep=None, engine="python")
    df.columns = [c.strip("<>").lower() for c in df.columns]
    if "date" in df and "time" in df:
        ts = pd.to_datetime(df["date"].astype(str) + " " + df["time"].astype(str))
    else:
        ts = pd.to_datetime(df["time"])
    df.index = pd.DatetimeIndex(ts).tz_localize("UTC") if ts.dt.tz is None else pd.DatetimeIndex(ts)
    df.index.name = "time"
    rename = {"tickvol": "tick_volume", "vol": "tick_volume"}
    df = df.rename(columns=rename)
    for c in RATE_COLUMNS:
        if c not in df:
            df[c] = 0.0
    return df[RATE_COLUMNS].astype(float).sort_index()


def synthetic_ohlc(n: int = 5000, start: str = "2025-01-06", timeframe: str = "M15",
                   price: float = 1.1000, vol: float = 0.0006, seed: int = 7,
                   spread_points: float = 10, regime_len: int = 400) -> pd.DataFrame:
    """Random-walk OHLC with alternating trend/range regimes. For tests only - not real data."""
    rng = np.random.default_rng(seed)
    minutes = TIMEFRAME_MINUTES[timeframe]
    idx = pd.date_range(start=start, periods=n * 2, freq=f"{minutes}min", tz="UTC")
    idx = idx[idx.day_of_week < 5][:n]  # weekdays only
    drift = np.zeros(n)
    for s in range(0, n, regime_len):
        drift[s:s + regime_len] = rng.choice([-1, 0, 0, 1]) * vol * 0.15
    rets = drift + rng.normal(0, vol, n)
    close = price * np.exp(np.cumsum(rets))  # vol is a fractional per-bar move
    open_ = np.concatenate([[price], close[:-1]])
    wick = np.abs(rng.normal(0, vol * 0.6, n)) * close
    high = np.maximum(open_, close) + wick
    low = np.minimum(open_, close) - np.abs(rng.normal(0, vol * 0.6, n)) * close
    df = pd.DataFrame({"open": open_, "high": high, "low": low, "close": close,
                       "tick_volume": rng.integers(50, 500, n).astype(float),
                       "spread": np.full(n, float(spread_points))}, index=idx)
    df.index.name = "time"
    return df


def bars_since(df: pd.DataFrame, when) -> int:
    return int((df.index > when).sum())


def bar_close_time(bar_open: pd.Timestamp, timeframe: str) -> pd.Timestamp:
    return bar_open + timedelta(minutes=TIMEFRAME_MINUTES[timeframe])
