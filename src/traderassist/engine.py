"""Live engine: scans markets, prepares signals, places confirmed trades, manages open trades.

UI-independent; the desktop app drives it from a worker thread.
"""
from __future__ import annotations

import logging
import threading
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

import pandas as pd

from . import MAGIC_NUMBER
from .analysis.news import NewsCalendar
from .analysis.sessions import after_day_end
from .broker.base import Broker, BrokerError
from .config import DEFAULT_MARKETS, Settings
from .data import TIMEFRAME_MINUTES
from .journal import Journal
from .learner import PatternModel
from .models import AccountKind, Direction, OrderPlan, Setup
from .risk import RiskState, floor_to_step, plan_order, position_risk
from .strategies import prepare
from .strategies.library import final_score, find_setups, frame_arrays

log = logging.getLogger(__name__)


@dataclass
class Signal:
    setup: Setup
    market: str
    expires: datetime
    plan: OrderPlan | None = None
    check_reasons: list[str] = field(default_factory=list)


class Engine:
    def __init__(self, settings: Settings, broker: Broker, journal: Journal,
                 news: NewsCalendar | None = None, model: PatternModel | None = None):
        self.s = settings
        self.broker = broker
        self.journal = journal
        self.news = news
        self.model = model
        self.symbols: dict[str, str] = {}       # market -> broker symbol
        self.missing: list[str] = []
        self.signals: dict[str, Signal] = {}
        self._seen: set[str] = set()
        self._last_bar: dict[str, pd.Timestamp] = {}
        self._atr: dict[str, float] = {}
        self._last_close: dict[str, tuple[pd.Timestamp, float]] = {}
        self._returns: pd.DataFrame | None = None
        self._lock = threading.RLock()
        self.messages: list[str] = []

    # ----------------------------------------------------------------- setup
    def resolve_markets(self) -> None:
        self.symbols.clear()
        self.missing.clear()
        for m in self.s.enabled_markets:
            sym = self.broker.resolve_symbol(m, DEFAULT_MARKETS[m], self.s.symbol_overrides.get(m, ""))
            if sym:
                self.symbols[m] = sym
            else:
                self.missing.append(m)
        if self.missing:
            self.note(f"Not found at this broker (set the name in Settings): {', '.join(self.missing)}")

    def note(self, msg: str) -> None:
        log.info(msg)
        self.messages.append(f"{datetime.now():%H:%M:%S}  {msg}")
        self.messages = self.messages[-200:]

    @property
    def account_kind(self) -> AccountKind:
        return self.broker.account().kind

    # ----------------------------------------------------------------- scanning
    def _frames(self, market: str):
        sym = self.symbols[market]
        e = self.broker.rates(sym, self.s.entry_timeframe, 700)
        h = self.broker.rates(sym, self.s.bias_timeframe, 400)
        if len(e) < 200 or len(h) < 120:
            raise BrokerError(f"Not enough price history for {sym} yet.")
        e, h = e.iloc[:-1], h.iloc[:-1]   # drop the bars still forming
        return e, h

    def scan(self) -> list[Signal]:
        """Check each market once per new closed bar. Returns newly created signals."""
        new: list[Signal] = []
        if self.news:
            self.news.refresh()
        closes = {}
        for market, sym in self.symbols.items():
            try:
                e, h = self._frames(market)
            except BrokerError as ex:
                self.note(str(ex))
                continue
            closes[sym] = h["close"]
            last = e.index[-1]
            if self._last_bar.get(market) == last:
                continue
            self._last_bar[market] = last
            spec = self.broker.symbol_spec(sym)
            frame = prepare(e, h, market, self.s.bias_timeframe, self.s.day_end_time_ny,
                            entry_tf=self.s.entry_timeframe)
            self._atr[sym] = float(frame["atr"].iloc[-1])
            self._last_close[sym] = (last, float(frame["close"].iloc[-1]))
            A = frame_arrays(frame, spec.point)
            for st in find_setups(A, len(frame) - 1, market, self.s.min_rr, self.s.strategies):
                st.symbol = sym
                sig = self._evaluate(st, market, last)
                if sig:
                    new.append(sig)
        if closes:
            self._returns = pd.DataFrame(closes).pct_change().iloc[-300:]
        self.expire()
        return new

    def _evaluate(self, st: Setup, market: str, bar_time: pd.Timestamp) -> Signal | None:
        if st.key in self._seen:
            return None
        self._seen.add(st.key)
        if self.model is not None and self.model.ready:
            st.model_prob = self.model.predict(st.features)
            st.reasons.append(f"Pattern model: {st.model_prob:.0%} chance of reaching 1R")
        st.score = final_score(sum(st.confluence.values()), st.model_prob)
        now = datetime.now(timezone.utc)
        if self.s.news_filter and self.news is not None:
            ev = self.news.blocking_event(market, now, self.s.news_before_min, self.s.news_after_min)
            if ev:
                self.journal.record_skipped(st, f"FILTERED: high-impact news {ev.currency} {ev.title} "
                                                f"at {ev.time:%H:%M} UTC")
                return None
            if not self.news.reliable:
                st.warnings.append("News calendar unavailable - check for big news before trading.")
            for ev in self.news.upcoming(market, now, 4):
                st.warnings.append(f"Upcoming news: {ev.currency} {ev.title} at "
                                   f"{ev.time.astimezone():%H:%M}")
        if st.score < self.s.min_score:
            if st.score >= self.s.min_score - 20:
                self.journal.record_skipped(st, f"FILTERED: score {st.score:.0f} below {self.s.min_score:.0f}")
            return None
        tf = TIMEFRAME_MINUTES[self.s.entry_timeframe]
        expires = (bar_time + timedelta(minutes=tf * (1 + self.s.signal_expiry_bars))).to_pydatetime()
        sig = Signal(st, market, expires)
        self.refresh_plan(sig)
        with self._lock:
            self.signals[st.key] = sig
        self.note(f"Signal: {st.direction.value} {st.symbol} ({st.strategy}, score {st.score:.0f})")
        return sig

    def expire(self) -> None:
        now = datetime.now(timezone.utc)
        with self._lock:
            for k in [k for k, s in self.signals.items() if s.expires <= now]:
                self.journal.record_skipped(self.signals[k].setup, "EXPIRED: not taken in time")
                del self.signals[k]

    # ----------------------------------------------------------------- risk
    def risk_state(self) -> RiskState:
        acct = self.broker.account()
        today = self.journal.today_stats(acct.kind.value)
        positions = self.broker.positions(MAGIC_NUMBER)
        open_risk = sum(position_risk(p, self.broker.loss_per_lot) for p in positions)
        return RiskState(day_start_balance=acct.balance - today["realized"],
                         realized_today=today["realized"], trades_today=today["trades"],
                         consecutive_losses=today["consecutive_losses"],
                         open_risk_money=open_risk, open_positions=positions)

    def refresh_plan(self, sig: Signal) -> None:
        try:
            st = sig.setup
            acct = self.broker.account()
            plan, chk = plan_order(st, self.broker.quote(st.symbol), self.broker.symbol_spec(st.symbol),
                                   acct, self.s, self.risk_state(), self.broker.loss_per_lot,
                                   self.broker.margin_required, self._returns)
            sig.plan, sig.check_reasons = plan, chk.reasons
        except BrokerError as e:
            sig.plan, sig.check_reasons = None, [str(e)]

    # ----------------------------------------------------------------- orders
    def place(self, key: str) -> int:
        """Place a signal's trade (called only after the user clicked Place). Returns journal id."""
        with self._lock:
            sig = self.signals.get(key)
            if sig is None:
                raise BrokerError("This signal has expired.")
            self.refresh_plan(sig)   # re-check everything at the current price
            if sig.plan is None:
                raise BrokerError("Trade blocked: " + " ".join(sig.check_reasons))
            plan = sig.plan
            acct = self.broker.account()
            if acct.kind is AccountKind.LIVE and not self.s.live_unlocked:
                raise BrokerError("Live trading is not enabled. Use Settings to switch to live.")
            ticket, fill = self.broker.open(plan.setup.symbol, plan.setup.direction, plan.volume,
                                            plan.stop, plan.target, MAGIC_NUMBER,
                                            f"TA {plan.setup.strategy[:12]}")
            spec = self.broker.symbol_spec(plan.setup.symbol)
            tid = self.journal.record_open(plan, ticket, fill, acct.login, acct.currency,
                                           acct.balance, spec.point)
            del self.signals[key]
            self.note(f"Placed {plan.setup.direction.value} {plan.volume} {plan.setup.symbol} "
                      f"@ {fill} (SL {plan.stop}, TP {plan.target}, risk {plan.risk_money:.2f})")
            return tid

    def skip(self, key: str, reason: str = "DECLINED by user") -> None:
        with self._lock:
            sig = self.signals.pop(key, None)
        if sig:
            self.journal.record_skipped(sig.setup, reason)

    def close_position(self, ticket: int) -> None:
        self.broker.close(ticket)
        self.note(f"Closed position {ticket} manually")
        self.sync()

    # ----------------------------------------------------------------- management
    def manage(self) -> None:
        """Partial profit at 1R, stop to break-even, ATR trailing, day-end close."""
        now = pd.Timestamp.now(tz="UTC")
        for p in self.broker.positions(MAGIC_NUMBER):
            row = self.journal.open_trade_by_ticket(p.ticket)
            if row is None:
                continue
            try:
                q = self.broker.quote(p.symbol)
                spec = self.broker.symbol_spec(p.symbol)
            except BrokerError:
                continue
            sign = p.direction.sign
            px = q.bid if p.direction is Direction.BUY else q.ask
            if self.s.day_end_close and after_day_end(now, self.s.day_end_time_ny):
                try:
                    self.broker.close(p.ticket)
                    self.journal.record_event(row["id"], "DAY_END", px, p.volume, "day-end close")
                    self.note(f"Day end: closed {p.symbol}")
                except BrokerError as e:
                    self.note(f"Day-end close failed for {p.symbol}: {e}")
                continue
            risk = abs(row["entry"] - row["sl_initial"])
            if risk <= 0:
                continue
            gained_r = (px - row["entry"]) * sign / risk
            min_gap = max(spec.stops_level, spec.freeze_level) * spec.point
            # 1) partial profit and break-even at 1R
            manage_1r = self.s.partial_close_fraction > 0 or self.s.move_to_breakeven
            if manage_1r and not row["partial_done"] and gained_r >= 1.0:
                vol = floor_to_step(row["volume"] * self.s.partial_close_fraction, spec.volume_step)
                try:
                    if self.s.partial_close_fraction > 0 and vol >= spec.volume_min and \
                            p.volume - vol >= spec.volume_min - 1e-12:
                        fill = self.broker.close(p.ticket, vol)
                        self.journal.record_event(row["id"], "TP1", fill, vol, "1R reached - partial close")
                        self.note(f"{p.symbol}: took partial profit ({vol} lots) at 1R")
                    else:
                        self.journal.record_event(row["id"], "TP1", px, 0, "1R reached (lot too small to split)")
                    if self.s.move_to_breakeven:
                        be = spec.round_price(row["entry"])
                        if abs(px - be) > min_gap and (px - be) * sign > 0:
                            self.broker.modify(p.ticket, be, p.tp)
                            self.journal.record_event(row["id"], "SL_MOVED", be, 0, "break-even", sl=be)
                except BrokerError as e:
                    self.note(f"{p.symbol}: trade management failed: {e}")
                continue
            # 2) trailing stop on each new closed bar
            last = self._last_close.get(p.symbol)
            atr_v = self._atr.get(p.symbol)
            if self.s.trailing_stop and last and atr_v and \
                    (last[1] - row["entry"]) * sign >= self.s.trail_after_r * risk:
                new_sl = spec.round_price(last[1] - sign * self.s.trail_atr_mult * atr_v)
                cur_sl = p.sl or row["sl_current"]
                if (new_sl - cur_sl) * sign > spec.point and (px - new_sl) * sign > min_gap:
                    try:
                        self.broker.modify(p.ticket, new_sl, p.tp)
                        self.journal.record_event(row["id"], "SL_MOVED", new_sl, 0, "trailing", sl=new_sl)
                        self.note(f"{p.symbol}: trailing stop moved to {new_sl}")
                    except BrokerError as e:
                        self.note(f"{p.symbol}: could not trail stop: {e}")

    def sync(self) -> list[int]:
        """Book closed trades (stopped, target hit, closed by hand) into the journal."""
        open_rows = self.journal.trades(status="OPEN")
        if open_rows.empty:
            if self.journal.excel_pending:
                self.journal.refresh_excel()
            return []
        since = datetime.fromisoformat(open_rows["open_time"].min()) - timedelta(minutes=5)
        deals = self.broker.closed_deals(since)
        tickets = {p.ticket for p in self.broker.positions()}
        acct = self.broker.account()
        closed = self.journal.apply_deals(deals, acct.balance, tickets)
        for tid in closed:
            t = self.journal.trades().set_index("id").loc[tid]
            self.note(f"Trade closed: {t.symbol} {t.exit_reason}, net {t.net:+.2f} ({t.r_multiple:+.2f}R)")
        if self.journal.excel_pending:
            self.journal.refresh_excel()
        return closed

    def tick(self) -> None:
        """Called every few seconds by the app."""
        self.manage()
        self.sync()
        with self._lock:
            sigs = list(self.signals.values())
        for sig in sigs:
            self.refresh_plan(sig)
        self.expire()
