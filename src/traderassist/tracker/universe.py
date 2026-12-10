"""Discovers every tradeable symbol at the broker and keeps a local price cache.

Each run fetches only recent bars (fast). Deep history for the baseline is fetched once per
symbol, a few symbols per run within a time budget, and kept on disk.
"""
from __future__ import annotations

import logging
import pickle
import re
import time
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path

import numpy as np
import pandas as pd

from ..config import DEFAULT_MARKETS, app_dir
from ..data import TIMEFRAME_MINUTES, rates_to_frame
from ..swing import SwapCost
from .scenarios import FORWARD_START

log = logging.getLogger(__name__)

try:
    import MetaTrader5 as mt5
except ImportError:  # pragma: no cover
    mt5 = None

TFS = ("M15", "H1", "H4", "D1")
WARMUP_DAYS = {"M15": 45, "H1": 150, "H4": 400, "D1": 1000}     # history needed before the forward start
DEEP_BARS = {"M15": 60000, "H1": 40000, "H4": 15000, "D1": 7000}
PRIORITY = ["EURUSD", "GBPUSD", "USDJPY", "XAUUSD", "US30", "NAS100", "GER40", "BTCUSD",
            "AUDUSD", "USDCAD", "USDCHF", "NZDUSD", "XAGUSD", "USOIL", "SPX500", "UK100", "JPN225"]

CLASS_RULES = [
    ("crypto", r"crypto|bitcoin|^#?(btc|eth|ltc|xrp|bch|ada|dot|doge|sol)"),
    ("forex", r"forex|fx|currenc"),
    ("metals", r"metal|gold|silver|xau|xag|xpt|xpd"),
    ("energy", r"energ|oil|gas|brent|wti"),
    ("indices", r"indic|index|cash"),
    ("stocks", r"stock|share|equit|nasdaq|nyse|\.us|\.uk|\.de"),
    ("commodities", r"commod|soft|agri|future"),
]


def classify(path: str, name: str) -> str:
    text = f"{path} {name}".lower()
    for cls, pat in CLASS_RULES:
        if re.search(pat, text):
            return cls
    return "other"


def canonical_market(symbol: str) -> str:
    """Map broker names (USA100, #BTCUSD...) to the app's market names where known."""
    n = symbol.lstrip("#._-!").upper()
    for market, aliases in DEFAULT_MARKETS.items():
        for a in aliases:
            if n == a.upper() or (n.startswith(a.upper()) and len(n) - len(a) <= 4):
                return market
    extra = {"USA500": "SPX500", "US500": "SPX500", "USOIL": "USOIL", "UK100": "UK100", "JPN225": "JPN225"}
    return extra.get(n, symbol)


@dataclass
class SymbolMeta:
    name: str
    market: str
    cls: str
    path: str
    description: str
    spec: object
    swap: SwapCost
    p75: float
    median: float


def cache_dir() -> Path:
    p = app_dir() / "tracker_cache"
    p.mkdir(parents=True, exist_ok=True)
    (p / "baseline").mkdir(exist_ok=True)
    return p


def _safe(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]", "_", name)


def load_cache(symbol: str) -> dict:
    f = cache_dir() / f"{_safe(symbol)}.pkl"
    if f.exists():
        try:
            return pickle.load(open(f, "rb"))
        except Exception:
            log.warning("Cache for %s unreadable; refetching", symbol)
    return {"deep": False}


def save_cache(symbol: str, c: dict) -> None:
    f = cache_dir() / f"{_safe(symbol)}.pkl"
    tmp = f.with_suffix(".tmp")
    pickle.dump(c, open(tmp, "wb"))
    tmp.replace(f)


def _merge(old: pd.DataFrame | None, new: pd.DataFrame) -> pd.DataFrame:
    if old is None or old.empty:
        return new
    if new.empty:
        return old
    out = pd.concat([old[old.index < new.index[0]], new])
    return out[~out.index.duplicated(keep="last")].sort_index()


class Universe:
    def __init__(self, broker):
        """broker: a connected MT5Broker (gives the server-time conversion)."""
        self.b = broker

    def symbols(self) -> list[tuple[str, str, str]]:
        """(name, path, description) of every symbol that can be traded in full."""
        out = []
        for s in mt5.symbols_get() or ():
            if s.trade_mode == mt5.SYMBOL_TRADE_MODE_FULL:
                out.append((s.name, s.path, s.description))
        prio = {p: i for i, p in enumerate(PRIORITY)}
        out.sort(key=lambda x: (prio.get(canonical_market(x[0]), 999), classify(x[1], x[0]), x[0]))
        return out

    def _rates(self, symbol: str, tf: str, count: int) -> pd.DataFrame:
        raw = None
        for attempt in range(3):
            raw = mt5.copy_rates_from_pos(symbol, getattr(mt5, f"TIMEFRAME_{tf}"), 0, int(count))
            if raw is not None and len(raw) > 0:
                break
            time.sleep(1.0)
        if raw is None or len(raw) == 0:
            return pd.DataFrame(columns=["open", "high", "low", "close", "tick_volume", "spread"],
                                index=pd.DatetimeIndex([], tz="UTC", name="time"))
        return rates_to_frame(raw, self.b.time_mode, self.b.fixed_offset_hours)

    def update(self, symbol: str, deep: bool = False) -> dict:
        """Refresh the cache for one symbol: recent bars always, deep history when asked."""
        c = load_cache(symbol)
        info = mt5.symbol_info(symbol)
        was_visible = bool(info.visible) if info else False
        mt5.symbol_select(symbol, True)
        now = pd.Timestamp.now(tz="UTC")
        try:
            for tf in TFS:
                if deep:
                    n = DEEP_BARS[tf]
                else:
                    have = c.get(tf)
                    since = (have.index[-1] - pd.Timedelta(days=3)) if have is not None and len(have) else \
                        FORWARD_START - pd.Timedelta(days=WARMUP_DAYS[tf])
                    n = (now - since).total_seconds() / 60 / TIMEFRAME_MINUTES[tf] + 50
                    n = min(max(n, 100), 99000)
                c[tf] = _merge(c.get(tf), self._rates(symbol, tf, n))
            if deep:
                c["deep"] = True
            c["meta"] = self._meta(symbol, c)
            c["updated"] = now
        finally:
            if not was_visible:
                mt5.symbol_select(symbol, False)   # leave the user's Market Watch as it was
        save_cache(symbol, c)
        return c

    def _meta(self, symbol: str, c: dict) -> SymbolMeta:
        i = mt5.symbol_info(symbol)
        spec = self.b.symbol_spec(symbol)
        m15 = c.get("M15")
        sp = m15["spread"].iloc[-6000:] if m15 is not None and len(m15) else pd.Series(dtype=float)
        sp = sp[sp > 0]
        p75 = float(np.percentile(sp, 75)) if len(sp) else float(i.spread or 0)
        med = float(np.median(sp)) if len(sp) else float(i.spread or 0)
        d1 = c.get("D1")
        price = float(d1["close"].iloc[-1]) if d1 is not None and len(d1) else float(i.bid or 1.0)
        swap = SwapCost.from_mt5(i.swap_long, i.swap_short, i.swap_mode, spec.point, spec.tick_size,
                                 spec.tick_value, spec.contract_size, price, i.swap_rollover3days)
        return SymbolMeta(name=symbol, market=canonical_market(symbol), cls=classify(i.path, symbol),
                          path=i.path, description=i.description, spec=spec, swap=swap, p75=p75, median=med)


def forward_slice(c: dict) -> dict:
    """The part of the cache needed for the forward record (warm-up + forward period)."""
    out = {}
    for tf in TFS:
        df = c.get(tf)
        if df is not None:
            out[tf] = df[df.index >= FORWARD_START - pd.Timedelta(days=WARMUP_DAYS[tf])]
    return out
