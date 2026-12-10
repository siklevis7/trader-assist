"""Free public market data (Yahoo Finance via the yfinance package): no broker or account needed.

Coverage per symbol: 15-minute bars for the last ~60 days, hourly for ~2 years, daily for decades.
The local cache keeps everything downloaded, so the short intraday history grows with each run.

Public data has no broker spreads or overnight fees, so a documented cost model per asset class is
applied (typical retail CFD costs; see COSTS). Only ticker symbols are sent to the data provider.
"""
from __future__ import annotations

import logging
import math
import pickle
import re
import time
import warnings
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from ..config import app_dir
from ..data import resample
from ..models import SymbolSpec
from ..swing import SwapCost

log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------- universe
# (ticker, name, class). Chosen to cover every major liquid market a retail trader can access.
FOREX = ["EURUSD", "GBPUSD", "USDJPY", "AUDUSD", "USDCAD", "USDCHF", "NZDUSD", "EURGBP", "EURJPY", "GBPJPY",
         "EURCHF", "EURAUD", "EURCAD", "AUDJPY", "CADJPY", "CHFJPY", "NZDJPY", "GBPCHF", "GBPAUD", "AUDNZD",
         "AUDCAD", "EURNZD", "GBPCAD", "GBPNZD", "NZDCAD", "AUDCHF", "CADCHF", "NZDCHF", "USDZAR", "USDMXN",
         "USDSEK", "USDNOK", "USDPLN", "USDSGD", "USDTRY"]
INDICES = [("^GSPC", "S&P 500"), ("^NDX", "Nasdaq 100"), ("^DJI", "Dow Jones 30"), ("^RUT", "Russell 2000"),
           ("^GDAXI", "Germany DAX 40"), ("^FTSE", "UK FTSE 100"), ("^FCHI", "France CAC 40"),
           ("^STOXX50E", "Euro Stoxx 50"), ("^IBEX", "Spain IBEX 35"), ("^AEX", "Netherlands AEX"),
           ("^SSMI", "Swiss SMI"), ("^N225", "Japan Nikkei 225"), ("^HSI", "Hong Kong Hang Seng"),
           ("^AXJO", "Australia ASX 200"), ("^KS11", "South Korea KOSPI"), ("^TWII", "Taiwan TAIEX"),
           ("^BSESN", "India Sensex"), ("^NSEI", "India Nifty 50"), ("^BVSP", "Brazil Bovespa"),
           ("^MXX", "Mexico IPC"), ("^GSPTSE", "Canada TSX"), ("000001.SS", "China Shanghai Composite"),
           ("^JN0U.JO", "South Africa Top 40")]
FUTURES = [("ES=F", "S&P 500 futures"), ("NQ=F", "Nasdaq 100 futures"), ("YM=F", "Dow futures"),
           ("RTY=F", "Russell 2000 futures"), ("GC=F", "Gold futures"), ("SI=F", "Silver futures"),
           ("HG=F", "Copper futures"), ("PL=F", "Platinum futures"), ("PA=F", "Palladium futures"),
           ("CL=F", "WTI crude oil futures"), ("BZ=F", "Brent crude futures"), ("NG=F", "Natural gas futures"),
           ("RB=F", "Gasoline futures"), ("HO=F", "Heating oil futures"), ("ZC=F", "Corn futures"),
           ("ZW=F", "Wheat futures"), ("ZS=F", "Soybean futures"), ("ZM=F", "Soybean meal futures"),
           ("ZL=F", "Soybean oil futures"), ("KC=F", "Coffee futures"), ("SB=F", "Sugar futures"),
           ("CC=F", "Cocoa futures"), ("CT=F", "Cotton futures"), ("LE=F", "Live cattle futures"),
           ("HE=F", "Lean hogs futures"), ("ZB=F", "US 30-year bond futures"), ("ZN=F", "US 10-year note futures"),
           ("ZF=F", "US 5-year note futures"), ("6E=F", "Euro FX futures"), ("6J=F", "Japanese yen futures"),
           ("6B=F", "British pound futures"), ("6A=F", "Australian dollar futures")]
CRYPTO = ["BTC", "ETH", "SOL", "XRP", "BNB", "ADA", "DOGE", "LTC", "BCH", "LINK", "DOT", "AVAX", "TRX", "XLM"]
ETFS = [("SPY", "S&P 500 ETF"), ("QQQ", "Nasdaq 100 ETF"), ("IWM", "Russell 2000 ETF"), ("DIA", "Dow ETF"),
        ("EFA", "Developed markets ETF"), ("EEM", "Emerging markets ETF"), ("VGK", "Europe ETF"),
        ("EWJ", "Japan ETF"), ("FXI", "China large-cap ETF"), ("EWZ", "Brazil ETF"), ("INDA", "India ETF"),
        ("EZA", "South Africa ETF"), ("TLT", "20+ year Treasury ETF"), ("IEF", "7-10 year Treasury ETF"),
        ("SHY", "1-3 year Treasury ETF"), ("HYG", "High-yield bond ETF"), ("LQD", "Corporate bond ETF"),
        ("GLD", "Gold ETF"), ("SLV", "Silver ETF"), ("USO", "Oil ETF"), ("UNG", "Natural gas ETF"),
        ("DBA", "Agriculture ETF"), ("DBC", "Commodities ETF"), ("CPER", "Copper ETF"),
        ("XLE", "Energy sector ETF"), ("XLF", "Financials sector ETF"), ("XLK", "Technology sector ETF"),
        ("XLV", "Health care sector ETF"), ("XLI", "Industrials sector ETF"), ("XLY", "Consumer discretionary ETF"),
        ("XLP", "Consumer staples ETF"), ("XLU", "Utilities sector ETF"), ("XLB", "Materials sector ETF"),
        ("XLRE", "Real estate sector ETF"), ("SMH", "Semiconductor ETF"), ("ARKK", "Innovation ETF"),
        ("VNQ", "REIT ETF")]
STOCKS = ["AAPL", "MSFT", "NVDA", "AMZN", "GOOGL", "META", "TSLA", "BRK-B", "JPM", "V", "UNH", "XOM", "JNJ",
          "WMT", "MA", "PG", "HD", "CVX", "LLY", "AVGO", "KO", "PEP", "COST", "MRK", "ABBV", "BAC", "ORCL",
          "ADBE", "CRM", "NFLX", "AMD", "INTC", "CSCO", "DIS", "MCD", "NKE", "PFE", "TMO", "ABT", "WFC", "GS",
          "MS", "C", "BA", "CAT", "GE", "IBM", "QCOM", "TXN", "HON", "UPS", "SBUX", "PYPL", "UBER", "SHOP",
          "T", "VZ", "PLTR", "COIN", "MU"]


def universe() -> list[tuple[str, str, str]]:
    out = [(f"{p}=X", f"{p[:3]}/{p[3:]}", "forex") for p in FOREX]
    out += [(t, n, "indices") for t, n in INDICES]
    out += [(t, n, "futures") for t, n in FUTURES]
    out += [(f"{c}-USD", f"{c} / US dollar", "crypto") for c in CRYPTO]
    out += [(t, n, "etfs") for t, n in ETFS]
    out += [(t, t, "stocks") for t in STOCKS]
    return out


# ---------------------------------------------------------------------------- cost model
# Round-trip spread as a fraction of price, and overnight financing per year (negative = you pay),
# set to typical retail CFD levels. Slippage of 25% of the spread is added on each side.
COSTS = {
    #           spread     long/yr  short/yr  triple-swap weekday (Mon=0; -1 = none)
    "forex":   (0.00010, -0.020, -0.020, 2),
    "indices": (0.00020, -0.060, -0.020, 4),
    "futures": (0.00030, 0.000, 0.000, -1),   # carry is already in futures prices
    "crypto":  (0.00100, -0.100, -0.100, -1),  # trades every day: no triple charge
    "etfs":    (0.00020, -0.060, -0.030, 4),
    "stocks":  (0.00050, -0.060, -0.030, 4),
}

# Which session rules the intraday strategies use for each kind of market.
SESSION_MARKET = {"forex": "EURUSD", "futures": "XAUUSD", "crypto": "BTCUSD"}
US_TICKERS = {"^GSPC", "^NDX", "^DJI", "^RUT", "ES=F", "NQ=F", "YM=F", "RTY=F"}
EUROPE = {"^GDAXI", "^FTSE", "^FCHI", "^STOXX50E", "^IBEX", "^AEX", "^SSMI"}


def session_market(ticker: str, cls: str) -> str:
    if ticker in US_TICKERS or cls in ("etfs", "stocks"):
        return "US30"          # New York cash session
    if ticker in EUROPE:
        return "GER40"         # London / Frankfurt session
    return SESSION_MARKET.get(cls, "EURUSD")


@dataclass
class PublicMeta:
    """Same fields the tracker uses from broker metadata, plus a cost fraction."""
    name: str
    market: str
    cls: str
    path: str
    description: str
    spec: SymbolSpec
    swap: SwapCost
    p75: float
    median: float
    cost_frac: float


def point_for(price: float) -> float:
    if not price or not math.isfinite(price) or price <= 0:
        return 0.01
    return 10.0 ** (math.floor(math.log10(price)) - 5)


def make_meta(ticker: str, name: str, cls: str, price: float) -> PublicMeta:
    spread, long_y, short_y, triple = COSTS[cls]
    pt = point_for(price)
    digits = max(0, -int(round(math.log10(pt))))
    spec = SymbolSpec(name=ticker, digits=digits, point=pt, tick_size=pt, tick_value=1.0,
                      volume_min=0.01, volume_max=100.0, volume_step=0.01)
    swap = SwapCost(long_y / 365, short_y / 365, triple)
    return PublicMeta(name=ticker, market=session_market(ticker, cls), cls=cls, path=cls, description=name,
                      spec=spec, swap=swap, p75=0.0, median=0.0, cost_frac=spread)


# ---------------------------------------------------------------------------- data
def cache_dir() -> Path:
    p = app_dir() / "public_cache"
    p.mkdir(parents=True, exist_ok=True)
    (p / "baseline").mkdir(exist_ok=True)
    return p


def safe(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]", "_", name)


def normalize(df: pd.DataFrame, daily: bool) -> pd.DataFrame:
    """yfinance frame -> UTC-indexed OHLC frame in the app's format (spread added later)."""
    if df is None or df.empty:
        return pd.DataFrame(columns=["open", "high", "low", "close", "tick_volume", "spread"],
                            index=pd.DatetimeIndex([], tz="UTC", name="time"))
    d = df.rename(columns=str.lower).copy()
    d = d.rename(columns={"volume": "tick_volume"})
    for c in ("open", "high", "low", "close"):
        if c not in d:
            raise ValueError(f"missing column {c}")
    if "tick_volume" not in d:
        d["tick_volume"] = 0.0
    idx = pd.DatetimeIndex(d.index)
    if daily:
        # daily bars: stamp each trading date at 12:00 UTC so every exchange maps to the right date
        dates = idx.tz_localize(None) if idx.tz is not None else idx
        idx = pd.DatetimeIndex(dates.normalize()).tz_localize("UTC") + pd.Timedelta(hours=12)
    else:
        idx = idx.tz_localize("UTC") if idx.tz is None else idx.tz_convert("UTC")
    d.index = idx
    d.index.name = "time"
    d = d[["open", "high", "low", "close", "tick_volume"]].astype(float)
    d = d[np.isfinite(d["close"]) & (d["close"] > 0)]
    d["high"] = d[["high", "open", "close"]].max(axis=1)
    d["low"] = d[["low", "open", "close"]].min(axis=1)
    d["spread"] = 0.0
    return d[~d.index.duplicated(keep="last")].sort_index()


def add_cost_spread(df: pd.DataFrame, cost_frac: float, point: float) -> pd.DataFrame:
    """Express the modelled spread in 'points' per bar, scaled to each bar's own price."""
    d = df.copy()
    d["spread"] = cost_frac * d["close"] / point
    return d


def _merge(old, new):
    if old is None or len(old) == 0:
        return new
    if new is None or len(new) == 0:
        return old
    out = pd.concat([old[old.index < new.index[0]], new])
    return out[~out.index.duplicated(keep="last")].sort_index()


def load(ticker: str) -> dict:
    f = cache_dir() / f"{safe(ticker)}.pkl"
    if f.exists():
        try:
            return pickle.load(open(f, "rb"))
        except Exception:
            log.warning("cache for %s unreadable", ticker)
    return {}


def save(ticker: str, c: dict) -> None:
    f = cache_dir() / f"{safe(ticker)}.pkl"
    tmp = f.with_suffix(".tmp")
    pickle.dump(c, open(tmp, "wb"))
    tmp.replace(f)


def _download(tickers: list[str], interval: str, period: str) -> dict[str, pd.DataFrame]:
    import yfinance as yf
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        raw = yf.download(tickers, interval=interval, period=period, group_by="ticker", progress=False,
                          auto_adjust=False, threads=True, multi_level_index=True)
    out = {}
    if raw is None or raw.empty:
        return out
    for t in tickers:
        try:
            sub = raw[t] if isinstance(raw.columns, pd.MultiIndex) else raw
            sub = sub.dropna(how="all")
            if len(sub):
                out[t] = sub
        except KeyError:
            continue
    return out


def update_all(items: list[tuple[str, str, str]], say=print, batch: int = 25,
               deadline: float | None = None) -> dict[str, dict]:
    """Refresh the cache for every ticker. Returns {ticker: cache} with M15/H1/H4/D1 and meta."""
    caches = {t: load(t) for t, _, _ in items}
    plan = [("M15", "15m", "60d", False), ("H1", "1h", None, False), ("D1", "1d", None, True)]
    for tf, interval, fixed_period, daily in plan:
        groups: dict[str, list[str]] = {}
        for t, _, _ in items:
            have = caches[t].get(tf)
            period = fixed_period or (("60d" if tf == "H1" else "3mo") if have is not None and len(have)
                                      else ("730d" if tf == "H1" else "max"))
            groups.setdefault(period, []).append(t)
        done = 0
        for period, ts in groups.items():
            for i in range(0, len(ts), batch):
                if deadline and time.time() > deadline:
                    say(f"Time budget reached while downloading {tf}; the rest refresh next run.")
                    break
                chunk = ts[i:i + batch]
                try:
                    got = _download(chunk, interval, period)
                except Exception as e:
                    say(f"Download problem for {tf} ({e}); continuing with saved data.")
                    got = {}
                for t, df in got.items():
                    try:
                        caches[t][tf] = _merge(caches[t].get(tf), normalize(df, daily))
                    except Exception as e:
                        log.warning("normalize %s %s: %s", t, tf, e)
                done += len(chunk)
                say(f"  {tf}: {done}/{len(items)} markets downloaded")
                time.sleep(0.5)   # be gentle with the free service
    for t, name, cls in items:
        c = caches[t]
        if c.get("H1") is not None and len(c["H1"]):
            c["H4"] = resample(c["H1"], "H4")
        ref = next((c[tf]["close"].iloc[-1] for tf in ("D1", "H1", "M15") if c.get(tf) is not None and len(c[tf])), None)
        if ref is None:
            continue
        meta = make_meta(t, name, cls, float(ref))
        for tf in ("M15", "H1", "H4", "D1"):
            if c.get(tf) is not None and len(c[tf]):
                c[tf] = add_cost_spread(c[tf], meta.cost_frac, meta.spec.point)
        c["meta"] = meta
        c["updated"] = pd.Timestamp.now(tz="UTC")
        save(t, c)
    return {t: c for t, c in caches.items() if "meta" in c}
