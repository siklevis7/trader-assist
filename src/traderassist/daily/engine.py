"""Runs every strategy on every market (in parallel) and keeps a compact summary on disk.

The full trade-by-trade history is only built for the market the user is looking at
(market_results), which takes about a second. The all-markets summary feeds the
"Which strategies work?" page, the Home page and "What to do today" for many markets at once.
"""
from __future__ import annotations

import logging
import os
import pickle
from concurrent.futures import ProcessPoolExecutor, as_completed

import numpy as np
import pandas as pd

from . import data
from .instructions import make_card
from .markets import BY_TICKER, MARKETS, POPULAR
from .strategies import STRATEGIES, prepare, run_all
from .verdicts import PERIODS, hold_growth, judge
from .whatif import follow

log = logging.getLogger(__name__)
SUMMARY_VERSION = 2


def market_results(ticker: str):
    """(results {strategy_key: SimResult}, prepared arrays, price frame) for one market, or None."""
    m = BY_TICKER[ticker]
    df = data.load(ticker)
    if df is None or len(df) < 30:
        return None
    return run_all(df, m), prepare(df, m.trades_weekends), df


def summarize_market(ticker: str) -> dict | None:
    got = market_results(ticker)
    if got is None:
        return None
    res, A, df = got
    year_ago = A["dates"][-1] - pd.DateOffset(years=1)
    out = {"cards": {}, "trades": {}, "hold": {}, "year": {}, "last": A["dates"][-1]}
    for k, r in res.items():
        out["cards"][k] = make_card(r)
        closed = [t for t in r.trades if not t.is_open]
        out["trades"][k] = (np.array([t.entry_date for t in closed], dtype="datetime64[ns]"),
                            np.array([t.ret for t in closed], dtype=float))
        if ticker in POPULAR:
            out["year"][k] = follow(r, A, year_ago, 1000.0).final_money
    for p, (_, start) in PERIODS.items():
        out["hold"][p] = hold_growth(df, start)
    c1, c0 = float(df["close"].iloc[-1]), float(df["close"].iloc[-2])
    out["price"] = (c1, (c1 / c0 - 1) * 100 if c0 else np.nan, pd.Timestamp(df.index[-1]))
    return out


def build_reports(markets: dict) -> dict:
    """The scorecard for every period, worked out once per price update (it takes a few seconds)."""
    return {p: judge(markets, p) for p in PERIODS}


def _cache_file():
    return data.data_dir() / "summary.pkl"


def load_summary() -> dict | None:
    """The saved summary if it matches the saved prices, else None."""
    try:
        with open(_cache_file(), "rb") as fh:
            s = pickle.load(fh)
    except Exception:
        return None
    if s.get("version") != SUMMARY_VERSION or s.get("prices_updated") != data.read_status().get("updated"):
        return None
    return s


def summarize_all(progress=None, workers: int | None = None) -> dict:
    progress = progress or (lambda *a: None)
    tickers = [m.ticker for m in MARKETS if data.load_raw(m.ticker) is not None]
    workers = workers or max(1, min(8, (os.cpu_count() or 2) - 1))
    markets: dict[str, dict] = {}
    total = len(tickers)
    progress(f"Checking every strategy on {total} markets...", 0, total)
    reports = None
    try:
        with ProcessPoolExecutor(max_workers=workers) as ex:
            futs = {ex.submit(summarize_market, t): t for t in tickers}
            for i, f in enumerate(as_completed(futs), 1):
                t = futs[f]
                try:
                    r = f.result()
                    if r is not None:
                        markets[t] = r
                except Exception as e:
                    log.warning("summary failed for %s: %s", t, e)
                if i % 5 == 0 or i == total:
                    progress(f"Checking every strategy: {i} of {total} markets done...", i, total)
            progress("Adding up the results...", total, total)
            reports = ex.submit(build_reports, markets).result()
    except Exception as e:              # helper processes not allowed: do it here, more slowly
        log.warning("parallel summary failed (%s); continuing one by one", e)
    for i, t in enumerate([t for t in tickers if t not in markets], 1):
        try:
            r = summarize_market(t)
            if r is not None:
                markets[t] = r
        except Exception as e:
            log.warning("summary failed for %s: %s", t, e)
        if i % 5 == 0:
            progress(f"Checking every strategy: {len(markets)} of {total} markets done...", len(markets), total)
    if reports is None or any(p not in reports for p in PERIODS):
        reports = build_reports(markets)
    s = {"version": SUMMARY_VERSION, "prices_updated": data.read_status().get("updated"), "markets": markets,
         "reports": reports}
    try:
        tmp = _cache_file().with_suffix(".tmp")
        with open(tmp, "wb") as fh:
            pickle.dump(s, fh)
        tmp.replace(_cache_file())
    except Exception as e:
        log.warning("could not save summary: %s", e)
    return s


def strategy_names() -> dict[str, str]:
    return {s.key: s.name for s in STRATEGIES}


# ----------------------------------------------------------------------------- per-market cache
_CACHE: dict[str, tuple] = {}


def clear_cache() -> None:
    _CACHE.clear()


def get_market(ticker: str):
    """market_results(ticker), remembered until the prices are updated."""
    if ticker not in _CACHE:
        got = market_results(ticker)
        if got is None:
            return None
        _CACHE[ticker] = got
    return _CACHE[ticker]


def get_markets(tickers: list[str], progress=None) -> dict[str, tuple]:
    """Results for several markets; computes missing ones in parallel. progress(msg, done, total)."""
    progress = progress or (lambda *a: None)
    missing = [t for t in tickers if t not in _CACHE]
    total = len(missing)
    if total > 3:
        try:
            with ProcessPoolExecutor(max_workers=max(1, min(8, (os.cpu_count() or 2) - 1))) as ex:
                futs = {ex.submit(market_results, t): t for t in missing}
                for i, f in enumerate(as_completed(futs), 1):
                    r = f.result()
                    if r is not None:
                        _CACHE[futs[f]] = r
                    progress(f"Working out every strategy: {i} of {total} markets...", i, total)
        except Exception as e:          # e.g. no permission to start helper processes: do it here
            log.warning("parallel run failed (%s); continuing one by one", e)
    for i, t in enumerate([t for t in missing if t not in _CACHE], 1):
        progress(f"Working out every strategy: {i} of {total} markets...", i, total)
        get_market(t)
    return {t: _CACHE[t] for t in tickers if t in _CACHE}


# ----------------------------------------------------------------------------- work done in helper processes
# These run in separate processes (see ui/procpool.py) so the window never freezes while they work.
_TOKEN = None


def _fresh(token) -> None:
    """Forget remembered results when the prices have been updated since (token = time of the last update)."""
    global _TOKEN
    if token != _TOKEN:
        clear_cache()
        _TOKEN = token


def whatif_market(ticker: str, start, money: float, share: float, token=None) -> dict | None:
    """{strategy_key: WhatIf} for one market, following every strategy from `start`."""
    _fresh(token)
    got = get_market(ticker)
    if got is None:
        return None
    res, A, _ = got
    return {k: follow(r, A, start, money, share) for k, r in res.items()}


def market_cards(ticker: str, token=None) -> list | None:
    """Today's instruction card of every strategy for one market."""
    _fresh(token)
    got = get_market(ticker)
    if got is None:
        return None
    return [make_card(r) for r in got[0].values()]


def noop() -> int:
    return os.getpid()
