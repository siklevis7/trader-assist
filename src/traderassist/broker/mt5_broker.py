"""MetaTrader 5 connection via the official MetaTrader5 Python package.

Connects to the MT5 terminal already installed and logged in on this PC. The app never asks for
or stores the account password. All calls are serialised with a lock because the MetaTrader5
package keeps one global connection.
"""
from __future__ import annotations

import logging
import math
import threading
import time
from datetime import datetime, timedelta, timezone

import pandas as pd

from ..data import TIMEFRAME_MINUTES, rates_to_frame, server_to_utc
from ..models import AccountInfo, AccountKind, Direction, Position, Quote, SymbolSpec
from .base import Broker, BrokerError, ClosedDeal

log = logging.getLogger(__name__)

try:
    import MetaTrader5 as mt5
except ImportError:  # pragma: no cover - only on systems without the package
    mt5 = None

RETCODE_MESSAGES = {
    10004: "Requote - price changed. Try again.",
    10006: "Request rejected by the broker.",
    10013: "Invalid request.",
    10014: "Invalid lot size for this symbol.",
    10015: "Invalid price.",
    10016: "Invalid stop-loss or take-profit (too close to price?).",
    10017: "Trading is disabled for this account or symbol.",
    10018: "Market is closed.",
    10019: "Not enough free margin.",
    10021: "No prices available right now.",
    10024: "Too many requests - wait a moment.",
    10026: "Auto-trading is disabled on the broker server.",
    10027: "Algo Trading is switched off in MetaTrader 5. Click the 'Algo Trading' button in the MT5 toolbar so it turns green, then try again.",
    10030: "Order filling mode not supported for this symbol.",
}

_TF = {}


def _tf(name: str) -> int:
    if not _TF and mt5 is not None:
        _TF.update({"M1": mt5.TIMEFRAME_M1, "M5": mt5.TIMEFRAME_M5, "M15": mt5.TIMEFRAME_M15,
                    "M30": mt5.TIMEFRAME_M30, "H1": mt5.TIMEFRAME_H1, "H4": mt5.TIMEFRAME_H4,
                    "D1": mt5.TIMEFRAME_D1})
    return _TF[name]


class MT5Broker(Broker):
    def __init__(self, terminal_path: str | None = None):
        self._lock = threading.RLock()
        self._path = terminal_path
        self._connected = False
        self._spec_cache: dict[str, SymbolSpec] = {}
        self.time_mode = "ny_plus_7"
        self.fixed_offset_hours = 0.0

    # ----------------------------------------------------------------- connection
    def connect(self) -> None:
        if mt5 is None:
            raise BrokerError("The MetaTrader5 package is not installed.")
        with self._lock:
            ok = mt5.initialize(self._path) if self._path else mt5.initialize()
            if not ok:
                code, msg = mt5.last_error()
                raise BrokerError(
                    "Could not connect to MetaTrader 5. Make sure MT5 is installed, open, and logged "
                    f"in to your account. (MT5 said: {msg} [{code}])")
            info = mt5.account_info()
            if info is None:
                raise BrokerError("MetaTrader 5 is open but not logged in to an account.")
            self._connected = True
            self._detect_server_time()
            log.info("Connected to MT5: %s #%s (%s)", info.server, info.login,
                     self.account().kind.value)

    def shutdown(self) -> None:
        with self._lock:
            if mt5 is not None and self._connected:
                mt5.shutdown()
            self._connected = False

    @property
    def connected(self) -> bool:
        return self._connected

    def _require(self) -> None:
        if not self._connected:
            raise BrokerError("Not connected to MetaTrader 5.")

    def _detect_server_time(self) -> None:
        """Check the broker's server clock against UTC; fall back to a fixed offset if needed."""
        now = datetime.now(timezone.utc)
        if now.weekday() >= 5 or (now.weekday() == 4 and now.hour >= 20):
            return  # market closed; keep the standard NY+7 assumption
        for sym in ("EURUSD", "GBPUSD", "USDJPY"):
            name = self.resolve_symbol(sym, [sym])
            if not name:
                continue
            tick = mt5.symbol_info_tick(name)
            if tick is None or not tick.time:
                continue
            server_naive = datetime.fromtimestamp(tick.time, tz=timezone.utc).replace(tzinfo=None)
            measured = round((server_naive - now.replace(tzinfo=None)).total_seconds() / 1800) / 2
            expected_utc = server_to_utc(pd.Series([server_naive]))[0]
            if abs((expected_utc - now).total_seconds()) > 45 * 60:
                self.time_mode, self.fixed_offset_hours = "fixed", measured
                log.warning("Broker server clock is not NY+7; using fixed offset %+.1fh", measured)
            return

    # ----------------------------------------------------------------- account
    def account(self) -> AccountInfo:
        with self._lock:
            self._require()
            a = mt5.account_info()
            if a is None:
                raise BrokerError("Lost connection to MetaTrader 5.")
            kind = AccountKind.LIVE if a.trade_mode == mt5.ACCOUNT_TRADE_MODE_REAL else AccountKind.DEMO
            return AccountInfo(login=a.login, kind=kind, currency=a.currency, balance=a.balance,
                               equity=a.equity, margin_free=a.margin_free, leverage=a.leverage,
                               server=a.server, company=a.company)

    # ----------------------------------------------------------------- symbols & prices
    def resolve_symbol(self, market: str, aliases: list[str], override: str = "") -> str | None:
        """Find the broker's name for a market, e.g. 'NAS100' -> 'USA100' or 'EURUSD' -> 'EURUSDb'."""
        with self._lock:
            self._require()
            if override:
                return override if mt5.symbol_select(override, True) else None
            all_syms = mt5.symbols_get() or ()
            names = [s.name for s in all_syms]

            def norm(n: str) -> str:
                # brokers add prefixes like '#BTCUSD' or '.US30' - ignore leading symbols
                return n.lstrip("#._-!").upper()

            exact = {norm(n): n for n in sorted(names, key=len, reverse=True)}
            for alias in aliases:  # exact match first (ignoring a prefix like '#')
                if alias.upper() in exact:
                    n = exact[alias.upper()]
                    if mt5.symbol_select(n, True):
                        return n
            for alias in aliases:  # then alias + suffix (e.g. EURUSD.r, EURUSDb)
                cands = sorted((n for n in names if norm(n).startswith(alias.upper())
                                and len(norm(n)) - len(alias) <= 4), key=len)
                for n in cands:
                    info = mt5.symbol_info(n)
                    if info is not None and info.trade_mode != mt5.SYMBOL_TRADE_MODE_DISABLED \
                            and mt5.symbol_select(n, True):
                        return n
            return None

    def symbol_spec(self, symbol: str) -> SymbolSpec:
        with self._lock:
            self._require()
            if symbol in self._spec_cache:
                return self._spec_cache[symbol]
            mt5.symbol_select(symbol, True)
            i = mt5.symbol_info(symbol)
            if i is None:
                raise BrokerError(f"Symbol {symbol} not found at this broker.")
            spec = SymbolSpec(
                name=i.name, digits=i.digits, point=i.point,
                tick_size=i.trade_tick_size or i.point, tick_value=i.trade_tick_value,
                volume_min=i.volume_min, volume_max=i.volume_max, volume_step=i.volume_step,
                stops_level=i.trade_stops_level, freeze_level=i.trade_freeze_level,
                contract_size=i.trade_contract_size,
                trade_allowed=i.trade_mode == mt5.SYMBOL_TRADE_MODE_FULL,
                currency_base=i.currency_base, currency_profit=i.currency_profit)
            self._spec_cache[symbol] = spec
            return spec

    def quote(self, symbol: str) -> Quote:
        with self._lock:
            self._require()
            t = mt5.symbol_info_tick(symbol)
            if t is None or t.bid <= 0:
                raise BrokerError(f"No price for {symbol} right now.")
            ts = server_to_utc(pd.Series([pd.Timestamp(t.time, unit="s")]), self.time_mode,
                               self.fixed_offset_hours)[0]
            return Quote(symbol, t.bid, t.ask, ts.to_pydatetime())

    def _copy_from_pos(self, symbol: str, timeframe: str, count: int, min_ok: int):
        """copy_rates_from_pos, retrying while MT5 downloads history it hasn't loaded yet."""
        raw = None
        for attempt in range(8):
            raw = mt5.copy_rates_from_pos(symbol, _tf(timeframe), 0, count)
            if raw is not None and len(raw) >= min_ok:
                return raw
            time.sleep(1.0 + attempt * 0.5)
        if raw is None:
            raise BrokerError(f"Could not load {timeframe} prices for {symbol}: {mt5.last_error()}")
        return raw   # fewer bars than hoped; callers check the length

    def rates(self, symbol: str, timeframe: str, count: int) -> pd.DataFrame:
        with self._lock:
            self._require()
            raw = self._copy_from_pos(symbol, timeframe, count, min(count, 200))
            return rates_to_frame(raw, self.time_mode, self.fixed_offset_hours)

    def rates_range(self, symbol: str, timeframe: str, start: datetime, end: datetime) -> pd.DataFrame:
        """History between two UTC times.

        Uses a bar COUNT rather than MT5's date-range call: the date-range call only returns
        history already cached in the terminal, while a count request makes MT5 download it.
        """
        with self._lock:
            self._require()
            s = pd.Timestamp(start).tz_convert("UTC") if pd.Timestamp(start).tzinfo else pd.Timestamp(start, tz="UTC")
            e = pd.Timestamp(end).tz_convert("UTC") if pd.Timestamp(end).tzinfo else pd.Timestamp(end, tz="UTC")
            now = pd.Timestamp.now(tz="UTC")
            minutes = (now - s).total_seconds() / 60
            count = int(minutes / TIMEFRAME_MINUTES[timeframe] * 5 / 7 * 1.15) + 500  # weekdays + margin
            raw = self._copy_from_pos(symbol, timeframe, count, int(count * 0.6))
            df = rates_to_frame(raw, self.time_mode, self.fixed_offset_hours)
            return df[(df.index >= s) & (df.index <= e)]

    def loss_per_lot(self, symbol: str, direction: Direction, entry: float, stop: float) -> float:
        with self._lock:
            self._require()
            action = mt5.ORDER_TYPE_BUY if direction is Direction.BUY else mt5.ORDER_TYPE_SELL
            p = mt5.order_calc_profit(action, symbol, 1.0, entry, stop)
            if p is None or not math.isfinite(p):
                return super().loss_per_lot(symbol, direction, entry, stop)
            return abs(p)

    def margin_required(self, symbol: str, direction: Direction, volume: float, price: float) -> float:
        with self._lock:
            self._require()
            action = mt5.ORDER_TYPE_BUY if direction is Direction.BUY else mt5.ORDER_TYPE_SELL
            m = mt5.order_calc_margin(action, symbol, volume, price)
            if m is None:
                raise BrokerError(f"Could not calculate margin for {symbol}: {mt5.last_error()}")
            return m

    # ----------------------------------------------------------------- positions & orders
    def positions(self, magic: int | None = None) -> list[Position]:
        with self._lock:
            self._require()
            out = []
            for p in mt5.positions_get() or ():
                if magic is not None and p.magic != magic:
                    continue
                ts = server_to_utc(pd.Series([pd.Timestamp(p.time, unit="s")]), self.time_mode,
                                   self.fixed_offset_hours)[0]
                out.append(Position(
                    ticket=p.ticket, symbol=p.symbol,
                    direction=Direction.BUY if p.type == mt5.POSITION_TYPE_BUY else Direction.SELL,
                    volume=p.volume, open_price=p.price_open, sl=p.sl, tp=p.tp,
                    open_time=ts.to_pydatetime(), profit=p.profit, comment=p.comment, magic=p.magic))
            return out

    def _filling(self, symbol: str) -> int:
        i = mt5.symbol_info(symbol)
        fm = i.filling_mode if i is not None else 0
        if fm & 1:
            return mt5.ORDER_FILLING_FOK
        if fm & 2:
            return mt5.ORDER_FILLING_IOC
        return mt5.ORDER_FILLING_RETURN

    def _send(self, request: dict) -> object:
        check = mt5.order_check(request)
        if check is None:
            raise BrokerError(f"MT5 could not check the order: {mt5.last_error()}")
        if check.retcode not in (0, mt5.TRADE_RETCODE_DONE):
            raise BrokerError(RETCODE_MESSAGES.get(check.retcode, f"Order check failed: {check.comment} [{check.retcode}]"))
        result = mt5.order_send(request)
        if result is None:
            raise BrokerError(f"MT5 did not respond to the order: {mt5.last_error()}")
        if result.retcode not in (mt5.TRADE_RETCODE_DONE, mt5.TRADE_RETCODE_PLACED,
                                  mt5.TRADE_RETCODE_DONE_PARTIAL):
            raise BrokerError(RETCODE_MESSAGES.get(result.retcode, f"Order failed: {result.comment} [{result.retcode}]"))
        return result

    def open(self, symbol: str, direction: Direction, volume: float, sl: float, tp: float,
             magic: int, comment: str) -> tuple[int, float]:
        with self._lock:
            self._require()
            t = mt5.symbol_info_tick(symbol)
            if t is None:
                raise BrokerError(f"No price for {symbol} right now.")
            buy = direction is Direction.BUY
            req = {
                "action": mt5.TRADE_ACTION_DEAL, "symbol": symbol, "volume": float(volume),
                "type": mt5.ORDER_TYPE_BUY if buy else mt5.ORDER_TYPE_SELL,
                "price": t.ask if buy else t.bid, "sl": float(sl), "tp": float(tp),
                "deviation": 20, "magic": magic, "comment": comment[:31],
                "type_time": mt5.ORDER_TIME_GTC, "type_filling": self._filling(symbol),
            }
            res = self._send(req)
            ticket = res.order
            # On hedging accounts the position ticket equals the opening order ticket; confirm.
            for p in mt5.positions_get(symbol=symbol) or ():
                if p.ticket == ticket or p.identifier == ticket:
                    return p.ticket, p.price_open
            return ticket, res.price or req["price"]

    def modify(self, ticket: int, sl: float, tp: float) -> None:
        with self._lock:
            self._require()
            ps = mt5.positions_get(ticket=ticket)
            if not ps:
                raise BrokerError(f"Position {ticket} is no longer open.")
            req = {"action": mt5.TRADE_ACTION_SLTP, "position": ticket, "symbol": ps[0].symbol,
                   "sl": float(sl), "tp": float(tp)}
            self._send(req)

    def close(self, ticket: int, volume: float | None = None) -> float:
        with self._lock:
            self._require()
            ps = mt5.positions_get(ticket=ticket)
            if not ps:
                raise BrokerError(f"Position {ticket} is no longer open.")
            p = ps[0]
            t = mt5.symbol_info_tick(p.symbol)
            if t is None:
                raise BrokerError(f"No price for {p.symbol} right now.")
            is_buy = p.type == mt5.POSITION_TYPE_BUY
            req = {
                "action": mt5.TRADE_ACTION_DEAL, "position": ticket, "symbol": p.symbol,
                "volume": float(volume if volume else p.volume),
                "type": mt5.ORDER_TYPE_SELL if is_buy else mt5.ORDER_TYPE_BUY,
                "price": t.bid if is_buy else t.ask, "deviation": 20, "magic": p.magic,
                "comment": "TraderAssist close", "type_time": mt5.ORDER_TIME_GTC,
                "type_filling": self._filling(p.symbol),
            }
            res = self._send(req)
            return res.price or req["price"]

    def closed_deals(self, since: datetime) -> list[ClosedDeal]:
        with self._lock:
            self._require()
            start = since - timedelta(days=1)
            end = datetime.now() + timedelta(days=2)
            deals = mt5.history_deals_get(start, end) or ()
            reasons = {mt5.DEAL_REASON_SL: "SL", mt5.DEAL_REASON_TP: "TP",
                       mt5.DEAL_REASON_SO: "STOPOUT", mt5.DEAL_REASON_EXPERT: "APP",
                       mt5.DEAL_REASON_CLIENT: "MANUAL", mt5.DEAL_REASON_MOBILE: "MANUAL",
                       mt5.DEAL_REASON_WEB: "MANUAL"}
            out = []
            since_utc = since if since.tzinfo else since.replace(tzinfo=timezone.utc)
            for d in deals:
                if d.entry not in (mt5.DEAL_ENTRY_OUT, mt5.DEAL_ENTRY_OUT_BY, mt5.DEAL_ENTRY_INOUT):
                    continue
                ts = server_to_utc(pd.Series([pd.Timestamp(d.time, unit="s")]), self.time_mode,
                                   self.fixed_offset_hours)[0].to_pydatetime()
                if ts < since_utc:
                    continue
                out.append(ClosedDeal(position_ticket=d.position_id, symbol=d.symbol,
                                      volume=d.volume, price=d.price, time=ts, profit=d.profit,
                                      commission=d.commission + getattr(d, "fee", 0.0),
                                      swap=d.swap, reason=reasons.get(d.reason, "OTHER")))
            return out
