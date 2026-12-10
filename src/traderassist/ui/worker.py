"""Background worker: owns the engine and broker so the window never freezes."""
from __future__ import annotations

import logging
import traceback
from datetime import datetime, timedelta, timezone

from PySide6.QtCore import QObject, QRunnable, Signal, Slot

from .. import MAGIC_NUMBER
from ..analysis.news import NewsCalendar
from ..backtest import apply_portfolio, passing_markets, report, run_market
from ..broker.base import BrokerError
from ..broker.mt5_broker import MT5Broker
from ..broker.paper import PaperBroker
from ..config import DEFAULT_MARKETS, Settings, app_dir
from ..engine import Engine
from ..journal import Journal
from ..learner import PatternModel, train
from ..models import AccountKind

log = logging.getLogger(__name__)

MODEL_PATH = app_dir() / "model" / "pattern_model"


class Worker(QObject):
    connected = Signal(dict)
    status = Signal(dict)
    signals_changed = Signal(list)
    positions = Signal(list)
    message = Signal(str)
    error = Signal(str)

    def __init__(self, settings: Settings):
        super().__init__()
        self.s = settings
        self.mt5: MT5Broker | None = None
        self.engine: Engine | None = None
        self.journal = Journal(app_dir() / "journal.db", settings.journal_file())
        self.news = NewsCalendar(app_dir() / "news_cache.json", settings.news_filter)
        MODEL_PATH.parent.mkdir(parents=True, exist_ok=True)
        self.model = PatternModel.load(MODEL_PATH)
        self.scanning = False
        self._msg_seen = 0

    # ----------------------------------------------------------------- lifecycle
    @Slot()
    def connect_broker(self):
        try:
            if self.mt5 is None:
                self.mt5 = MT5Broker()
            self.mt5.connect()
            real = self.mt5.account()
            if self.s.paper_mode:
                broker = PaperBroker(self.mt5, app_dir() / "paper_account.json",
                                     currency=real.currency,
                                     commission_per_lot=self.s.commission_per_lot)
            else:
                broker = self.mt5
            self.engine = Engine(self.s, broker, self.journal, self.news, self.model)
            self.engine.resolve_markets()
            self.connected.emit({"ok": True, "real_kind": real.kind.value, "server": real.server,
                                 "company": real.company, "login": real.login,
                                 "symbols": dict(self.engine.symbols),
                                 "missing": list(self.engine.missing)})
            self._flush_messages()
            self.tick()
        except BrokerError as e:
            self.connected.emit({"ok": False, "error": str(e)})
        except Exception as e:
            log.exception("connect failed")
            self.connected.emit({"ok": False, "error": f"Unexpected error: {e}"})

    @Slot()
    def disconnect_broker(self):
        self.scanning = False
        self.engine = None
        if self.mt5:
            self.mt5.shutdown()

    @Slot(bool)
    def set_scanning(self, on: bool):
        self.scanning = on and self.engine is not None
        self.message.emit("Scanning started." if self.scanning else "Scanning paused.")

    def reload_model(self):
        self.model = PatternModel.load(MODEL_PATH)
        if self.engine:
            self.engine.model = self.model

    # ----------------------------------------------------------------- periodic work
    @Slot()
    def tick(self):
        if self.engine is None:
            return
        try:
            self.engine.tick()
            if self.scanning:
                self.engine.scan()
            self._emit_state()
        except BrokerError as e:
            self.error.emit(str(e))
        except Exception as e:
            log.exception("tick failed")
            self.error.emit(f"Unexpected error (details in the log file): {e}")
        self._flush_messages()

    def _flush_messages(self):
        if self.engine is None:
            return
        msgs = self.engine.messages
        for m in msgs[self._msg_seen:]:
            self.message.emit(m)
        self._msg_seen = len(msgs)

    def _emit_state(self):
        e = self.engine
        acct = e.broker.account()
        st = e.risk_state()
        kind = acct.kind.value
        perf = self.journal.performance(kind)
        self.status.emit({
            "kind": kind, "currency": acct.currency, "balance": acct.balance,
            "equity": acct.equity, "login": acct.login, "server": acct.server,
            "realized_today": st.realized_today, "trades_today": st.trades_today,
            "day_start": st.day_start_balance, "daily_limit_pct": self.s.daily_loss_limit_pct,
            "open_risk": st.open_risk_money, "scanning": self.scanning,
            "news": self.news.status, "model": bool(self.model and self.model.ready),
            "excel_error": self.journal.excel_error, "perf": perf,
            "streak": st.consecutive_losses,
        })
        sigs = []
        for key, sig in list(e.signals.items()):
            s = sig.setup
            p = sig.plan
            sigs.append({
                "key": key, "symbol": s.symbol, "market": sig.market, "strategy": s.strategy,
                "direction": s.direction.value, "score": s.score, "model_prob": s.model_prob,
                "entry": p.entry if p else s.entry, "stop": p.stop if p else s.stop,
                "target": p.target if p else s.target, "tp1": s.tp1, "rr": s.rr,
                "volume": p.volume if p else None, "risk_money": p.risk_money if p else None,
                "risk_pct": p.risk_pct if p else None, "reasons": list(s.reasons),
                "confluence": dict(s.confluence), "warnings": list(s.warnings),
                "blocked": list(sig.check_reasons) if p is None else [],
                "expires": sig.expires.isoformat(), "currency": acct.currency,
            })
        self.signals_changed.emit(sigs)
        pos = []
        for p in e.broker.positions(MAGIC_NUMBER):
            pos.append({"ticket": p.ticket, "symbol": p.symbol, "direction": p.direction.value,
                        "volume": p.volume, "open_price": p.open_price, "sl": p.sl, "tp": p.tp,
                        "profit": p.profit, "open_time": p.open_time.isoformat()})
        self.positions.emit(pos)

    # ----------------------------------------------------------------- user actions
    @Slot(str)
    def place(self, key: str):
        if self.engine is None:
            return
        try:
            self.engine.place(key)
            self._emit_state()
        except BrokerError as e:
            self.error.emit(str(e))
        except Exception as e:
            log.exception("place failed")
            self.error.emit(f"Order failed unexpectedly (nothing may have been sent): {e}")
        self._flush_messages()

    @Slot(str)
    def skip(self, key: str):
        if self.engine:
            self.engine.skip(key)
            self._emit_state()

    @Slot(int)
    def close_position(self, ticket: int):
        if self.engine is None:
            return
        try:
            self.engine.close_position(ticket)
            self._emit_state()
        except BrokerError as e:
            self.error.emit(str(e))
        self._flush_messages()


class JobSignals(QObject):
    progress = Signal(str)
    done = Signal(object)
    failed = Signal(str)


class BacktestJob(QRunnable):
    """Loads history from MT5 and runs the backtest (and optionally trains the model)."""

    def __init__(self, mt5: MT5Broker, settings: Settings, markets: list[str], months: int,
                 overrides: dict[str, str], train_model: bool = False):
        super().__init__()
        self.mt5, self.s, self.markets, self.months = mt5, settings, markets, months
        self.overrides = overrides
        self.train_model = train_model
        self.signals = JobSignals()

    @Slot()
    def run(self):
        try:
            end = datetime.now(timezone.utc)
            start = end - timedelta(days=31 * self.months)
            all_trades = []
            for m in self.markets:
                sym = self.mt5.resolve_symbol(m, DEFAULT_MARKETS[m], self.overrides.get(m, ""))
                if not sym:
                    self.signals.progress.emit(f"{m}: not available at this broker - skipped")
                    continue
                self.signals.progress.emit(f"{m}: loading {self.months} months of history...")
                e = self.mt5.rates_range(sym, self.s.entry_timeframe, start, end)
                h = self.mt5.rates_range(sym, self.s.bias_timeframe, start - timedelta(days=30), end)
                if len(e) < 500:
                    self.signals.progress.emit(f"{m}: only {len(e)} bars available - skipped. "
                                               "Open a chart of it in MT5 to download more history.")
                    continue
                spec = self.mt5.symbol_spec(sym)
                self.signals.progress.emit(f"{m}: testing {len(e)} bars...")
                trades = run_market(e.iloc[:-1], h.iloc[:-1], m, spec, self.s)
                all_trades += trades
                self.signals.progress.emit(f"{m}: {len(trades)} setups simulated")
            result = {"trades_all": len(all_trades)}
            if self.train_model:
                self.signals.progress.emit("Training the pattern model (walk-forward)...")
                model, rep = train(all_trades)
                if model is not None:
                    model.save(MODEL_PATH)
                else:   # a model that no longer proves itself must not keep scoring signals
                    for ext in (".joblib", ".json"):
                        MODEL_PATH.with_suffix(ext).unlink(missing_ok=True)
                result["train_text"] = rep.text()
                result["accepted"] = rep.accepted
            model = PatternModel.load(MODEL_PATH) if self.train_model else None
            df = apply_portfolio(all_trades, self.s, model=model)
            rep = report(df)
            result.update({"report": rep, "passing": passing_markets(rep), "df": df,
                           "start": start, "end": end})
            self.signals.done.emit(result)
        except BrokerError as e:
            self.signals.failed.emit(str(e))
        except Exception as e:
            log.exception("backtest failed")
            self.signals.failed.emit(f"{e}\n\n{traceback.format_exc(limit=3)}")
