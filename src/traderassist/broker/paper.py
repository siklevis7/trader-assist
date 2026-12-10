"""Paper trading: real MT5 prices, simulated orders. Nothing is ever sent to the broker."""
from __future__ import annotations

import json
import logging
import os
import threading
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from ..models import AccountInfo, AccountKind, Direction, Position, Quote, SymbolSpec
from .base import Broker, BrokerError, ClosedDeal, PriceSource

log = logging.getLogger(__name__)


class PaperBroker(Broker):
    def __init__(self, prices: PriceSource, state_file: Path, starting_balance: float = 10_000.0,
                 currency: str = "USD", commission_per_lot: float = 0.0, clock=None):
        self.prices = prices
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self.state_file = Path(state_file)
        self.commission_per_lot = commission_per_lot
        self._lock = threading.RLock()
        self._state = {"balance": starting_balance, "currency": currency, "next_ticket": 1,
                       "positions": [], "deals": [], "last_check": None}
        self._load()

    # ----------------------------------------------------------------- persistence
    def _load(self) -> None:
        if self.state_file.exists():
            try:
                self._state.update(json.loads(self.state_file.read_text(encoding="utf-8")))
            except (OSError, json.JSONDecodeError) as e:
                log.error("Paper account file unreadable (%s); starting fresh", e)

    def _save(self) -> None:
        tmp = self.state_file.with_suffix(".tmp")
        tmp.write_text(json.dumps(self._state, indent=1, default=str), encoding="utf-8")
        os.replace(tmp, self.state_file)

    def reset(self, starting_balance: float) -> None:
        with self._lock:
            self._state = {"balance": starting_balance, "currency": self._state["currency"],
                           "next_ticket": 1, "positions": [], "deals": [], "last_check": None}
            self._save()

    # ----------------------------------------------------------------- price passthrough
    def symbol_spec(self, symbol: str) -> SymbolSpec:
        return self.prices.symbol_spec(symbol)

    def quote(self, symbol: str) -> Quote:
        return self.prices.quote(symbol)

    def rates(self, symbol: str, timeframe: str, count: int) -> pd.DataFrame:
        return self.prices.rates(symbol, timeframe, count)

    def rates_range(self, symbol, timeframe, start, end) -> pd.DataFrame:
        return self.prices.rates_range(symbol, timeframe, start, end)

    def resolve_symbol(self, market, aliases, override=""):
        return self.prices.resolve_symbol(market, aliases, override)

    def loss_per_lot(self, symbol, direction, entry, stop) -> float:
        return self.prices.loss_per_lot(symbol, direction, entry, stop)

    # ----------------------------------------------------------------- account
    def _pnl(self, p: dict, exit_price: float, volume: float) -> float:
        spec = self.prices.symbol_spec(p["symbol"])
        sign = 1 if p["direction"] == "BUY" else -1
        return sign * (exit_price - p["open_price"]) / spec.tick_size * spec.tick_value * volume

    def account(self) -> AccountInfo:
        with self._lock:
            self.update()
            floating = 0.0
            for p in self._state["positions"]:
                try:
                    q = self.prices.quote(p["symbol"])
                    floating += self._pnl(p, q.bid if p["direction"] == "BUY" else q.ask, p["volume"])
                except BrokerError:
                    pass
            bal = self._state["balance"]
            return AccountInfo(login=0, kind=AccountKind.PAPER, currency=self._state["currency"],
                               balance=bal, equity=bal + floating, margin_free=bal + floating,
                               leverage=100, server="Paper", company="TraderAssist")

    def margin_required(self, symbol, direction, volume, price) -> float:
        spec = self.prices.symbol_spec(symbol)
        return volume * spec.contract_size * price / 100.0  # assume 1:100

    # ----------------------------------------------------------------- orders
    def positions(self, magic: int | None = None) -> list[Position]:
        with self._lock:
            self.update()
            return [Position(ticket=p["ticket"], symbol=p["symbol"], direction=Direction(p["direction"]),
                             volume=p["volume"], open_price=p["open_price"], sl=p["sl"], tp=p["tp"],
                             open_time=datetime.fromisoformat(p["open_time"]), magic=p["magic"],
                             comment=p["comment"])
                    for p in self._state["positions"] if magic is None or p["magic"] == magic]

    def open(self, symbol, direction, volume, sl, tp, magic, comment) -> tuple[int, float]:
        with self._lock:
            q = self.prices.quote(symbol)
            price = q.ask if direction is Direction.BUY else q.bid
            ticket = self._state["next_ticket"]
            self._state["next_ticket"] += 1
            self._state["positions"].append({
                "ticket": ticket, "symbol": symbol, "direction": direction.value,
                "volume": volume, "open_price": price, "sl": sl, "tp": tp,
                "open_time": self.clock().isoformat(), "magic": magic,
                "comment": comment})
            self._state["balance"] -= self.commission_per_lot * volume / 2
            self._save()
            return ticket, price

    def _find(self, ticket: int) -> dict:
        for p in self._state["positions"]:
            if p["ticket"] == ticket:
                return p
        raise BrokerError(f"Position {ticket} is no longer open.")

    def modify(self, ticket, sl, tp) -> None:
        with self._lock:
            self.update()   # settle everything up to now under the OLD stop first
            p = self._find(ticket)
            p["sl"], p["tp"] = sl, tp
            self._save()

    def _exit(self, p: dict, price: float, volume: float, reason: str, when: datetime) -> None:
        volume = min(volume, p["volume"])
        profit = self._pnl(p, price, volume)
        commission = -self.commission_per_lot * volume / 2
        self._state["balance"] += profit + commission
        self._state["deals"].append({"position_ticket": p["ticket"], "symbol": p["symbol"],
                                     "volume": volume, "price": price, "time": when.isoformat(),
                                     "profit": profit, "commission": commission, "swap": 0.0,
                                     "reason": reason})
        p["volume"] = round(p["volume"] - volume, 8)
        if p["volume"] <= 1e-9:
            self._state["positions"].remove(p)

    def close(self, ticket, volume=None) -> float:
        with self._lock:
            self.update()
            p = self._find(ticket)
            q = self.prices.quote(p["symbol"])
            price = q.bid if p["direction"] == "BUY" else q.ask
            self._exit(p, price, volume or p["volume"], "APP", self.clock())
            self._save()
            return price

    def closed_deals(self, since: datetime) -> list[ClosedDeal]:
        with self._lock:
            self.update()
            since = since if since.tzinfo else since.replace(tzinfo=timezone.utc)
            out = []
            for d in self._state["deals"]:
                t = datetime.fromisoformat(d["time"])
                if t >= since:
                    out.append(ClosedDeal(**{**d, "time": t}))
            return out

    # ----------------------------------------------------------------- SL/TP simulation
    def update(self) -> None:
        """Check stops and targets: each COMPLETED M1 bar exactly once, then the live price.

        A bar is never re-checked after the stop has been moved, so moving the stop to break-even
        cannot be 'hit' by price movement that happened before the move.
        """
        with self._lock:
            changed = False
            cutoff = pd.Timestamp(self.clock()).floor("min")   # bars before this are complete
            for p in list(self._state["positions"]):
                try:
                    bars = self.prices.rates(p["symbol"], "M1", 240)
                    start = pd.Timestamp(p.get("checked_to") or
                                         pd.Timestamp(p["open_time"]).floor("min"))
                    # strictly after: skips the minute the trade opened in and bars already checked
                    bars = bars[(bars.index > start) & (bars.index < cutoff)]
                    q = self.prices.quote(p["symbol"])
                except BrokerError:
                    continue
                buy = p["direction"] == "BUY"
                spread = q.ask - q.bid
                closed = False
                for ts, b in bars.iterrows():
                    # Bars are bid prices: a buy exits on bid, a sell exits on ask (= bid + spread).
                    lo, hi = (b.low, b.high) if buy else (b.low + spread, b.high + spread)
                    hit_sl = p["sl"] and ((lo <= p["sl"]) if buy else (hi >= p["sl"]))
                    hit_tp = p["tp"] and ((hi >= p["tp"]) if buy else (lo <= p["tp"]))
                    when = (ts + pd.Timedelta(seconds=59)).to_pydatetime()
                    if hit_sl:   # if both in one bar, assume the worse outcome
                        self._exit(p, p["sl"], p["volume"], "SL", when)
                        closed = True
                        break
                    if hit_tp:
                        self._exit(p, p["tp"], p["volume"], "TP", when)
                        closed = True
                        break
                    p["checked_to"] = ts.isoformat()
                changed = changed or closed or len(bars) > 0
                if closed:
                    continue
                # live price: a gap through the stop fills at the (worse) market price
                px = q.bid if buy else q.ask
                now = self.clock()
                if p["sl"] and ((px <= p["sl"]) if buy else (px >= p["sl"])):
                    self._exit(p, px, p["volume"], "SL", now)
                    changed = True
                elif p["tp"] and ((px >= p["tp"]) if buy else (px <= p["tp"])):
                    self._exit(p, p["tp"], p["volume"], "TP", now)
                    changed = True
            if changed:
                self._save()
