"""One-click strategy tracker. Run it any time; it needs no input.

  python -m traderassist.tracker.run            (normal run, ~40-minute budget, opens dashboard)
  python -m traderassist.tracker.run --budget 10 --no-open

Every run: connect to MT5 -> refresh recent prices for every tradeable symbol -> recompute the
forward record of every scenario -> spend the remaining time budget loading full history and
building baselines for symbols that don't have one yet -> write and open the dashboard.
"""
from __future__ import annotations

import argparse
import logging
import os
import pickle
import sys
import time
import traceback
import webbrowser
from concurrent.futures import ProcessPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path

import pandas as pd

from ..config import documents_dir
from ..logging_setup import setup_logging
from .report import build, write_csv, write_html
from .scenarios import CODE_VERSION, FORWARD_START, compute_symbol
from .universe import Universe, cache_dir, forward_slice, load_cache, _safe

log = logging.getLogger("traderassist.tracker")


def out_dir() -> Path:
    p = documents_dir() / "Tracker"
    p.mkdir(parents=True, exist_ok=True)
    return p


def say(msg: str) -> None:
    print(f"{datetime.now():%H:%M:%S}  {msg}", flush=True)
    log.info(msg)


def _job(sym: str, c: dict, data: dict, lo, hi) -> dict:
    m = c["meta"]
    return {"symbol": sym, "market": m.market, "data": data, "spec": m.spec, "swap": m.swap,
            "p75": m.p75, "median": m.median, "cost_frac": getattr(m, "cost_frac", 0.0), "lo": lo, "hi": hi}


_BASELINE_DIR: Path | None = None     # set per data source


def _baseline_file(sym: str) -> Path:
    base = _BASELINE_DIR or (cache_dir() / "baseline")
    return base / f"{_safe(sym)}.pkl"


def compute_all(caches: dict, workers: int, deadline: float | None) -> tuple[dict, dict, dict, int]:
    """Forward record for every market, then baselines (cached) while time allows."""
    forward, baseline, errors = {}, {}, {}
    jobs = [_job(s, c, forward_slice(c), FORWARD_START, None) for s, c in caches.items()]
    say(f"Computing the forward record (since {FORWARD_START:%Y-%m-%d}) for {len(jobs)} markets x "
        f"every scenario using {workers} CPU workers...")
    with ProcessPoolExecutor(max_workers=workers) as pool:
        futs = {pool.submit(compute_symbol, j): j["symbol"] for j in jobs}
        for k, fut in enumerate(as_completed(futs), 1):
            s = futs[fut]
            try:
                res = fut.result()
                forward[s] = res["results"]
                if res["errors"]:
                    errors[s] = res["errors"]
            except Exception as e:
                errors[s] = [f"forward failed: {e}"]
            if k % 25 == 0 or k == len(jobs):
                say(f"Forward record: {k}/{len(jobs)} markets")
        todo = []
        for s in caches:
            b = load_baseline(s)
            if b is not None:
                baseline[s] = b
            else:
                todo.append(s)
        say(f"Baselines ready for {len(baseline)} markets; building {len(todo)} more (saved, so only once)...")
        futs = {}
        for s in todo:
            c = caches[s]
            futs[pool.submit(compute_symbol, _job(s, c, {tf: c[tf] for tf in ("M15", "H1", "H4", "D1") if tf in c},
                                                  None, FORWARD_START))] = s
        left = len(futs)
        for k, fut in enumerate(as_completed(futs), 1):
            s = futs[fut]
            try:
                res = fut.result()
                baseline[s] = res["results"]
                pickle.dump({"version": CODE_VERSION, "results": res["results"]}, open(_baseline_file(s), "wb"))
            except Exception as e:
                errors.setdefault(s, []).append(f"baseline failed: {e}")
            left -= 1
            if k % 25 == 0 or left == 0:
                say(f"Baselines: {k}/{len(futs)} built")
            if deadline and time.time() > deadline and left:
                say(f"Time budget reached; {left} baselines will finish on the next run.")
                for f in futs:
                    f.cancel()
                break
    return forward, baseline, errors, max(0, len(todo) - sum(1 for s in todo if s in baseline))


def run_public(budget_min: float, open_page: bool, workers: int) -> Path:
    """Default: free public market data (no broker, no account)."""
    global _BASELINE_DIR
    from . import public_data as pdp
    t0 = time.time()
    deadline = t0 + budget_min * 60
    _BASELINE_DIR = pdp.cache_dir() / "baseline"
    items = pdp.universe()
    say(f"Strategy Tracker starting - no input needed. Downloading free market data for {len(items)} markets "
        "(forex, indices, futures, crypto, ETFs, stocks)...")
    try:
        caches = pdp.update_all(items, say=say, deadline=t0 + budget_min * 60 * 0.5)
    except Exception as e:
        say(f"Download failed ({e}); using saved data if there is any.")
        caches = {t: c for t, c in ((t, pdp.load(t)) for t, _, _ in items) if "meta" in c}
    if not caches:
        return write_offline("No market data could be downloaded (no internet connection?).", open_page)
    latest = max(c["D1"].index[-1] for c in caches.values() if c.get("D1") is not None and len(c["D1"]))
    say(f"Data ready for {len(caches)} markets (latest daily bar {latest:%Y-%m-%d}).")
    forward, baseline, errors, pending = compute_all(caches, workers, deadline)
    note = f"{pending} markets still building their baseline" if pending else ""
    missing = len(items) - len(caches)
    if missing:
        note = (note + "; " if note else "") + f"{missing} markets returned no data"
    return finish({s: c["meta"] for s, c in caches.items()}, forward, baseline, errors, note, open_page, t0,
                  source="Free public market data (Yahoo Finance) with a modelled retail cost per asset class")


def load_baseline(sym: str) -> dict | None:
    f = _baseline_file(sym)
    if not f.exists():
        return None
    try:
        b = pickle.load(open(f, "rb"))
        return b["results"] if b.get("version") == CODE_VERSION else None
    except Exception:
        return None


def run(budget_min: float, open_page: bool, workers: int) -> Path:
    t0 = time.time()
    deadline = t0 + budget_min * 60
    from ..broker.base import BrokerError
    from ..broker.mt5_broker import MT5Broker

    say("Strategy Tracker starting - no input needed. Connecting to MetaTrader 5...")
    terminal = find_terminal()
    if terminal:
        say(f"MT5 found at {terminal} (it will be started if it isn't running)")
    broker = MT5Broker(terminal)
    try:
        broker.connect()
    except BrokerError as e:
        say(f"Could not connect: {e}")
        return run_from_cache(str(e), open_page, workers, t0)
    acct = broker.account()
    say(f"Connected: {acct.server} #{acct.login} ({acct.kind.value})")
    uni = Universe(broker)
    symbols = uni.symbols()
    say(f"Found {len(symbols)} tradeable markets at the broker.")

    # ---- Phase A: recent prices for every market (budget: up to 60% of the time)
    caches: dict[str, dict] = {}
    phase_a_end = t0 + budget_min * 60 * 0.6
    stale = 0
    for i, (sym, _path, _desc) in enumerate(symbols, 1):
        if time.time() < phase_a_end:
            try:
                caches[sym] = uni.update(sym, deep=False)
            except Exception as e:
                log.warning("update %s failed: %s", sym, e)
                c = load_cache(sym)
                if "meta" in c:
                    caches[sym] = c
        else:
            c = load_cache(sym)          # out of time: use what is on disk
            if "meta" in c:
                caches[sym] = c
                stale += 1
        if i % 25 == 0 or i == len(symbols):
            say(f"Prices refreshed: {i}/{len(symbols)} markets")
    if stale:
        say(f"{stale} markets used cached prices (time budget); they refresh on the next run.")

    # ---- Forward record for every market
    say(f"Computing the forward record (since {FORWARD_START:%Y-%m-%d}) for {len(caches)} markets "
        f"x every scenario using {workers} CPU workers...")
    forward: dict[str, dict] = {}
    errors: dict[str, list] = {}
    jobs = [_job(s, c, forward_slice(c), FORWARD_START, None) for s, c in caches.items()]
    with ProcessPoolExecutor(max_workers=workers) as pool:
        futs = {pool.submit(compute_symbol, j): j["symbol"] for j in jobs}
        for k, fut in enumerate(as_completed(futs), 1):
            sym = futs[fut]
            try:
                res = fut.result()
                forward[sym] = res["results"]
                if res["errors"]:
                    errors[sym] = res["errors"]
            except Exception as e:
                errors[sym] = [f"forward failed: {e}"]
            if k % 25 == 0 or k == len(jobs):
                say(f"Forward record: {k}/{len(jobs)} markets")

    # ---- Phase B: baselines (full history), as many as the budget allows
    baseline: dict[str, dict] = {}
    todo = []
    for sym, _p, _d in symbols:
        b = load_baseline(sym)
        if b is not None:
            baseline[sym] = b
        elif sym in caches:
            todo.append(sym)
    say(f"Baselines ready for {len(baseline)} markets; {len(todo)} still to build.")
    batch = max(1, workers)
    with ProcessPoolExecutor(max_workers=workers) as pool:
        while todo and time.time() < deadline - 120:
            chunk, todo = todo[:batch], todo[batch:]
            jobs = []
            for sym in chunk:
                try:
                    c = caches[sym] if caches[sym].get("deep") else uni.update(sym, deep=True)
                    caches[sym] = c
                    jobs.append(_job(sym, c, {tf: c[tf] for tf in ("M15", "H1", "H4", "D1") if tf in c},
                                     None, FORWARD_START))
                except Exception as e:
                    errors.setdefault(sym, []).append(f"history download failed: {e}")
            futs = {pool.submit(compute_symbol, j): j["symbol"] for j in jobs}
            for fut in as_completed(futs):
                sym = futs[fut]
                try:
                    res = fut.result()
                    baseline[sym] = res["results"]
                    pickle.dump({"version": CODE_VERSION, "results": res["results"]},
                                open(_baseline_file(sym), "wb"))
                except Exception as e:
                    errors.setdefault(sym, []).append(f"baseline failed: {e}")
            say(f"Baselines: {len(baseline)} done, {len(todo)} remaining "
                f"({(deadline - time.time()) / 60:.0f} min of budget left)")
    if todo:
        say(f"{len(todo)} baselines will be built on the next runs (they are saved, so this only happens once).")
    broker.shutdown()

    return finish({s: c["meta"] for s, c in caches.items()}, forward, baseline, errors,
                  note=(f"{len(todo)} markets still loading history" if todo else ""), open_page=open_page,
                  started=t0)


def finish(metas, forward, baseline, errors, note, open_page, started,
           source: str = "MetaTrader 5 broker data (real spreads and overnight fees)") -> Path:
    fwd_trades = sum(len(df) for res in forward.values() for df in res.values())
    base_trades = sum(len(df) for res in baseline.values() for df in res.values())
    info = {"updated": datetime.now().strftime("%Y-%m-%d %H:%M"), "markets": len(forward),
            "deep": len(baseline), "forward_days": max(0, (pd.Timestamp.now(tz="UTC") - FORWARD_START).days),
            "fwd_trades": fwd_trades, "base_trades": base_trades, "note": note, "source": source,
            "costs": ({k: {"spread_pct": v[0] * 100, "long_pct_yr": v[1] * 100, "short_pct_yr": v[2] * 100}
                       for k, v in __import__("traderassist.tracker.public_data", fromlist=["COSTS"]).COSTS.items()}
                      if source.startswith("Free") else None),
            "errors": {k: v[:5] for k, v in list(errors.items())[:200]}}
    say("Writing the dashboard...")
    rep = build(metas, forward, {s: r for s, r in baseline.items() if s in metas}, info)
    page = write_html(rep, out_dir() / "dashboard.html")
    write_csv(rep, out_dir() / "tracker_results.csv")
    pickle.dump(rep, open(out_dir() / "last_report.pkl", "wb"))
    say(f"Done in {(time.time() - started) / 60:.1f} min. Dashboard: {page}")
    if open_page:
        webbrowser.open(page.as_uri())
    return page


def find_terminal() -> str | None:
    """Locate an installed MT5 terminal (any broker's build, e.g. 'HFM Metatrader 5')."""
    import glob
    roots = [os.environ.get("ProgramFiles", r"C:\Program Files"),
             os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"),
             os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs")]
    found = []
    for r in roots:
        if r and os.path.isdir(r):
            found += glob.glob(os.path.join(r, "*", "terminal64.exe"))
            found += glob.glob(os.path.join(r, "*", "*", "terminal64.exe"))
    found.sort(key=lambda p: (0 if "hfm" in p.lower() else 1, p))
    return found[0] if found else None


def run_from_cache(reason: str, open_page: bool, workers: int, t0: float) -> Path:
    """MT5 unavailable: recompute everything from prices already saved on disk, clearly labelled."""
    caches = {}
    for f in sorted(cache_dir().glob("*.pkl")):
        try:
            c = pickle.load(open(f, "rb"))
        except Exception:
            continue
        if "meta" in c:
            caches[c["meta"].name] = c
    if not caches:
        return write_offline(reason, open_page)
    last_bar = max(c["H1"].index[-1] for c in caches.values() if c.get("H1") is not None and len(c["H1"]))
    say(f"Using saved prices for {len(caches)} markets (latest bar {last_bar:%Y-%m-%d %H:%M} UTC).")
    forward, baseline, errors = {}, {}, {}
    with ProcessPoolExecutor(max_workers=workers) as pool:
        fj = {pool.submit(compute_symbol, _job(s, c, forward_slice(c), FORWARD_START, None)): s
              for s, c in caches.items()}
        for fut in as_completed(fj):
            res = fut.result()
            forward[fj[fut]] = res["results"]
            if res["errors"]:
                errors[fj[fut]] = res["errors"]
        todo = [s for s in caches if load_baseline(s) is None]
        for s in caches:
            b = load_baseline(s)
            if b is not None:
                baseline[s] = b
        bj = {pool.submit(compute_symbol, _job(s, caches[s], {tf: caches[s][tf] for tf in ("M15", "H1", "H4", "D1")
                                                           if tf in caches[s]}, None, FORWARD_START)): s
              for s in todo}
        for k, fut in enumerate(as_completed(bj), 1):
            s = bj[fut]
            res = fut.result()
            baseline[s] = res["results"]
            pickle.dump({"version": CODE_VERSION, "results": res["results"]}, open(_baseline_file(s), "wb"))
            say(f"Baselines: {k}/{len(bj)}")
    note = (f"MT5 NOT CONNECTED - using saved prices up to {last_bar:%Y-%m-%d}. Open MT5 and run again "
            f"for live data. ({reason})")
    return finish({s: c["meta"] for s, c in caches.items()}, forward, baseline, errors, note, open_page, t0)


def write_offline(reason: str, open_page: bool) -> Path:
    """MT5 unavailable: show the last results with a clear note instead of failing silently."""
    last = out_dir() / "last_report.pkl"
    if last.exists():
        rep = pickle.load(open(last, "rb"))
        rep["run"]["note"] = f"MT5 NOT CONNECTED - showing results from {rep['run']['updated']}. ({reason})"
        page = write_html(rep, out_dir() / "dashboard.html")
    else:
        page = out_dir() / "dashboard.html"
        page.write_text(f"<!DOCTYPE html><html><head><meta charset='utf-8'><title>Strategy Tracker</title></head>"
                        f"<body style='font-family:Segoe UI;padding:40px'><h1>Strategy Tracker</h1>"
                        f"<p>Could not connect to MetaTrader 5, and there are no earlier results yet.</p>"
                        f"<p>Open MT5, log in to your account, then run the tracker again.</p>"
                        f"<p style='color:gray'>{reason}</p></body></html>", encoding="utf-8")
    if open_page:
        webbrowser.open(page.as_uri())
    return page


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Strategy Tracker")
    ap.add_argument("--budget", type=float, default=40, help="time budget in minutes (default 40)")
    ap.add_argument("--no-open", action="store_true", help="don't open the dashboard when done")
    ap.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 2) - 1))
    ap.add_argument("--source", choices=["public", "mt5"], default="public",
                    help="public = free market data, no account (default); mt5 = your MetaTrader 5 broker")
    a = ap.parse_args(argv)
    setup_logging()
    for h in logging.getLogger().handlers:      # progress goes to the console via say(); log file keeps detail
        if type(h) is logging.StreamHandler:
            h.setLevel(logging.WARNING)
    logging.getLogger("yfinance").setLevel(logging.CRITICAL)   # missing tickers are reported in the dashboard
    try:
        if a.source == "mt5":
            run(a.budget, not a.no_open, a.workers)
        else:
            run_public(a.budget, not a.no_open, a.workers)
        return 0
    except Exception:
        traceback.print_exc()
        say("The tracker hit an unexpected error (details above and in the log file).")
        return 1


if __name__ == "__main__":
    sys.exit(main())
