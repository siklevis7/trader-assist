"""Trading-session timing in exchange-local time (handles daylight saving automatically)."""
from __future__ import annotations

import numpy as np
import pandas as pd

from ..config import MARKET_SESSIONS

LONDON = "Europe/London"
NEW_YORK = "America/New_York"

# Entry windows (local time, minutes from midnight): when day traders are most active.
WINDOWS = {
    "london": (LONDON, 8 * 60, 12 * 60),        # 08:00-12:00 London
    "newyork": (NEW_YORK, 8 * 60, 12 * 60),     # 08:00-12:00 New York
    "newyork_cash": (NEW_YORK, 9 * 60 + 30, 12 * 60 + 30),  # US index cash open
}

INDEX_MARKETS = {"US30", "NAS100"}


def _minutes(idx: pd.DatetimeIndex, tz: str) -> np.ndarray:
    local = idx.tz_convert(tz)
    return np.asarray(local.hour * 60 + local.minute)


def session_windows(market: str) -> list[str]:
    out = []
    for s in MARKET_SESSIONS.get(market, ["london", "newyork"]):
        out.append("newyork_cash" if s == "newyork" and market in INDEX_MARKETS else s)
    return out


def in_session(idx: pd.DatetimeIndex, market: str) -> np.ndarray:
    """True for bars inside one of the market's active entry windows."""
    mask = np.zeros(len(idx), dtype=bool)
    for w in session_windows(market):
        tz, a, b = WINDOWS[w]
        m = _minutes(idx, tz)
        mask |= (m >= a) & (m < b)
    weekday = np.asarray(idx.tz_convert(NEW_YORK).day_of_week)
    return mask & (weekday < 5)


def session_open_times(idx: pd.DatetimeIndex, market: str) -> pd.Series:
    """For each bar, the UTC open time of the session window it belongs to (NaT if none)."""
    out = pd.Series(pd.NaT, index=idx, dtype="datetime64[ns, UTC]")
    for w in session_windows(market):
        tz, a, b = WINDOWS[w]
        local = idx.tz_convert(tz)
        m = np.asarray(local.hour * 60 + local.minute)
        inside = (m >= a) & (m < b)
        if not inside.any():
            continue
        opens = local.normalize() + pd.Timedelta(minutes=a)
        out[inside] = pd.DatetimeIndex(opens[inside]).tz_convert("UTC")
    return out


def after_day_end(ts: pd.Timestamp, day_end_ny: str = "16:45") -> bool:
    hh, mm = (int(x) for x in day_end_ny.split(":"))
    local = ts.tz_convert(NEW_YORK)
    return local.hour * 60 + local.minute >= hh * 60 + mm


def day_end_mask(idx: pd.DatetimeIndex, day_end_ny: str = "16:45") -> np.ndarray:
    hh, mm = (int(x) for x in day_end_ny.split(":"))
    m = _minutes(idx, NEW_YORK)
    return m >= hh * 60 + mm


def trading_day(idx: pd.DatetimeIndex) -> pd.Index:
    """Trading day label that rolls over at 17:00 New York (the FX day boundary)."""
    ny = idx.tz_convert(NEW_YORK)
    return (ny + pd.Timedelta(hours=7)).normalize().tz_localize(None)


def asian_range_mask(idx: pd.DatetimeIndex) -> np.ndarray:
    m = _minutes(idx, LONDON)
    return m < 7 * 60
