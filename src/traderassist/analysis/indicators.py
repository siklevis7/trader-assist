"""Technical indicators (pandas, no external TA library)."""
from __future__ import annotations

import numpy as np
import pandas as pd


def ema(s: pd.Series, n: int) -> pd.Series:
    return s.ewm(span=n, adjust=False, min_periods=n).mean()


def sma(s: pd.Series, n: int) -> pd.Series:
    return s.rolling(n, min_periods=n).mean()


def true_range(df: pd.DataFrame) -> pd.Series:
    prev = df["close"].shift(1)
    return pd.concat([df["high"] - df["low"], (df["high"] - prev).abs(),
                      (df["low"] - prev).abs()], axis=1).max(axis=1)


def atr(df: pd.DataFrame, n: int = 14) -> pd.Series:
    """Wilder's ATR."""
    return true_range(df).ewm(alpha=1 / n, adjust=False, min_periods=n).mean()


def rsi(s: pd.Series, n: int = 14) -> pd.Series:
    d = s.diff()
    up = d.clip(lower=0).ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    rs = up / dn.replace(0, np.nan)
    return (100 - 100 / (1 + rs)).fillna(100.0).where(dn.notna())


def adx(df: pd.DataFrame, n: int = 14) -> pd.DataFrame:
    """Returns columns adx, plus_di, minus_di."""
    up = df["high"].diff()
    dn = -df["low"].diff()
    plus_dm = np.where((up > dn) & (up > 0), up, 0.0)
    minus_dm = np.where((dn > up) & (dn > 0), dn, 0.0)
    tr = true_range(df).ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    pdi = 100 * pd.Series(plus_dm, index=df.index).ewm(alpha=1 / n, adjust=False, min_periods=n).mean() / tr
    mdi = 100 * pd.Series(minus_dm, index=df.index).ewm(alpha=1 / n, adjust=False, min_periods=n).mean() / tr
    dx = 100 * (pdi - mdi).abs() / (pdi + mdi).replace(0, np.nan)
    return pd.DataFrame({"adx": dx.ewm(alpha=1 / n, adjust=False, min_periods=n).mean(),
                         "plus_di": pdi, "minus_di": mdi})


def bollinger(s: pd.Series, n: int = 20, k: float = 2.0) -> pd.DataFrame:
    m = sma(s, n)
    sd = s.rolling(n, min_periods=n).std(ddof=0)
    return pd.DataFrame({"mid": m, "upper": m + k * sd, "lower": m - k * sd})


def keltner(df: pd.DataFrame, n: int = 20, k: float = 1.5) -> pd.DataFrame:
    m = ema(df["close"], n)
    a = atr(df, n)
    return pd.DataFrame({"mid": m, "upper": m + k * a, "lower": m - k * a})


def swing_points(df: pd.DataFrame, left: int = 3, right: int = 3) -> tuple[pd.Series, pd.Series]:
    """Fractal swing highs/lows, confirmed only after `right` bars (no look-ahead).

    Returned series are aligned to the bar on which the swing becomes KNOWN, holding the price of
    the swing; NaN elsewhere.
    """
    w = left + right + 1
    center_hi = df["high"].shift(right)
    center_lo = df["low"].shift(right)
    sh = center_hi.where(center_hi == df["high"].rolling(w).max())
    sl = center_lo.where(center_lo == df["low"].rolling(w).min())
    return sh, sl


def percentile_rank(s: pd.Series, n: int = 100) -> pd.Series:
    """Where the latest value sits within the last n values (0-100)."""
    return s.rolling(n, min_periods=n // 2).apply(lambda x: (x[:-1] < x[-1]).mean() * 100, raw=True)
