"""Daily prices for every market, fetched from free public data and saved on this PC.

* The first update downloads each market's full daily history (about 1-3 minutes for all markets).
* Later updates only download the last few weeks and add them to what is saved.
* Only market symbols (like "GC=F" for gold) are sent to the data service - nothing about the user.
* A day still in progress is ignored until that market has closed, so instructions are always
  based on completed days.
"""
from __future__ import annotations

import json
import logging
import pickle
import time
import warnings
from pathlib import Path

import numpy as np
import pandas as pd

from ..config import app_dir
from ..tracker.public_data import normalize, safe
from .markets import BY_TICKER, MARKETS, Market

log = logging.getLogger(__name__)

US_CLOSE_UTC_HOUR = 22          # after this hour (UTC) the day's bar is treated as complete


def data_dir() -> Path:
    p = app_dir() / "daily_prices"
    p.mkdir(parents=True, exist_ok=True)
    return p


def _file(ticker: str) -> Path:
    return data_dir() / f"{safe(ticker)}.pkl"


def _status_file() -> Path:
    return data_dir() / "status.json"


def read_status() -> dict:
    try:
        return json.loads(_status_file().read_text(encoding="utf-8"))
    except Exception:
        return {}


def _write_status(st: dict) -> None:
    _status_file().write_text(json.dumps(st, indent=1), encoding="utf-8")


def load_raw(ticker: str) -> pd.DataFrame | None:
    f = _file(ticker)
    if not f.exists():
        return None
    try:
        with open(f, "rb") as fh:
            return pickle.load(fh)
    except Exception:
        log.warning("saved prices for %s unreadable", ticker)
        return None


def completed(df: pd.DataFrame, market: Market, now: pd.Timestamp | None = None) -> pd.DataFrame:
    """Drop today's bar while that market may still be trading."""
    if df is None or df.empty:
        return df
    now = now or pd.Timestamp.now(tz="UTC")
    today = now.tz_convert(None).normalize()
    last = pd.Timestamp(df.index[-1])
    last = (last.tz_convert(None) if last.tzinfo else last).normalize()
    if last > today:
        return df.iloc[:-1]
    if last == today and (market.trades_weekends or now.hour < US_CLOSE_UTC_HOUR):
        return df.iloc[:-1]
    return df


def load(ticker: str) -> pd.DataFrame | None:
    df = load_raw(ticker)
    if df is None or df.empty:
        return None
    return completed(df, BY_TICKER[ticker]) if ticker in BY_TICKER else df


def _merge(old: pd.DataFrame | None, new: pd.DataFrame) -> pd.DataFrame:
    if old is None or old.empty:
        return new
    if new is None or new.empty:
        return old
    out = pd.concat([old[old.index < new.index[0]], new])
    return out[~out.index.duplicated(keep="last")].sort_index()


def _download(tickers: list[str], period: str) -> dict[str, pd.DataFrame]:
    import yfinance as yf
    logging.getLogger("yfinance").setLevel(logging.CRITICAL)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        raw = yf.download(tickers, interval="1d", period=period, group_by="ticker", progress=False,
                          auto_adjust=False, threads=True, multi_level_index=True)
    out = {}
    if raw is None or raw.empty:
        return out
    for t in tickers:
        try:
            sub = raw[t] if isinstance(raw.columns, pd.MultiIndex) else raw
        except KeyError:
            continue
        sub = sub.dropna(how="all")
        if len(sub):
            out[t] = sub
    return out


def needs_update(max_age_hours: float = 6.0) -> bool:
    st = read_status()
    if not st.get("updated"):
        return True
    age = pd.Timestamp.now(tz="UTC") - pd.Timestamp(st["updated"])
    return age > pd.Timedelta(hours=max_age_hours)


def update(markets: list[Market] | None = None, progress=None, batch: int = 25) -> dict:
    """Download new daily prices. progress(message, done, total) is called as it goes.

    Returns {"ok": n, "failed": [tickers], "updated": iso time}.
    """
    markets = markets or MARKETS
    progress = progress or (lambda *a: None)
    have = {m.ticker: load_raw(m.ticker) for m in markets}
    groups: dict[str, list[str]] = {}
    for m in markets:
        old = have[m.ticker]
        groups.setdefault("1mo" if old is not None and len(old) > 300 else "max", []).append(m.ticker)
    total, done, ok, failed = len(markets), 0, 0, []
    for period, tickers in groups.items():
        for i in range(0, len(tickers), batch):
            chunk = tickers[i:i + batch]
            progress(f"Downloading prices ({done} of {total} markets done)...", done, total)
            got = {}
            for attempt in range(2):
                try:
                    got = _download(chunk, period)
                    break
                except Exception as e:     # network hiccup: try once more, then keep saved prices
                    log.warning("download failed (%s), attempt %d", e, attempt + 1)
                    time.sleep(2)
            for t in chunk:
                df = got.get(t)
                if df is None:
                    failed.append(t)
                    continue
                try:
                    new = normalize(df, daily=True)[["open", "high", "low", "close"]]
                    merged = _merge(have[t], new)
                    tmp = _file(t).with_suffix(".tmp")
                    with open(tmp, "wb") as fh:
                        pickle.dump(merged, fh)
                    tmp.replace(_file(t))
                    ok += 1
                except Exception as e:
                    log.warning("could not save %s: %s", t, e)
                    failed.append(t)
            done += len(chunk)
            time.sleep(0.3)        # be gentle with the free service
    progress(f"Prices downloaded for {ok} of {total} markets.", total, total)
    st = {"updated": pd.Timestamp.now(tz="UTC").isoformat(), "ok": ok, "failed": failed}
    if ok:
        _write_status(st)
    return st


def latest_prices(markets: list[Market] | None = None) -> dict[str, tuple[float, float, pd.Timestamp]]:
    """{ticker: (last close, change vs previous close in %, date)} from saved prices."""
    out = {}
    for m in markets or MARKETS:
        df = load(m.ticker)
        if df is None or len(df) < 2:
            continue
        c1, c0 = float(df["close"].iloc[-1]), float(df["close"].iloc[-2])
        out[m.ticker] = (c1, (c1 / c0 - 1) * 100 if c0 else np.nan, pd.Timestamp(df.index[-1]))
    return out
