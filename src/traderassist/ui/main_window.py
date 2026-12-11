"""Main application window."""
from __future__ import annotations

import logging
import os
from dataclasses import asdict
from datetime import datetime, timezone

from PySide6.QtCore import QThread, QThreadPool, QTimer, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QFont
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDoubleSpinBox, QFormLayout, QFrame,
                               QGridLayout, QGroupBox, QHBoxLayout, QHeaderView, QLabel,
                               QLineEdit, QMainWindow, QMessageBox, QPlainTextEdit, QPushButton,
                               QScrollArea, QSpinBox, QTableWidget, QTableWidgetItem, QTabWidget,
                               QTextBrowser, QTimeEdit, QVBoxLayout, QWidget)

from .. import APP_NAME, __version__
from ..config import DEFAULT_MARKETS, Settings, app_dir, save_settings
from ..stats import fmt_pf
from ..updater import check_for_update
from .common import ACCENT_FILL, AMBER, C, CARD, GREEN, RED, RULE
from .dialogs import LiveUnlockDialog, confirm_live_order
from .worker import BacktestJob, Worker

log = logging.getLogger(__name__)

STRATEGY_NAMES = {"h1_trend_breakout": "H1 trend breakout", "trend_pullback": "Trend pullback", "opening_range_breakout": "Opening-range breakout",
                  "level_sweep_reversal": "Liquidity sweep reversal", "squeeze_breakout": "Squeeze breakout"}

STYLE = f"""
#badge {{ border-radius: 6px; padding: 4px 12px; font-weight: 500; color: white; }}
#card {{ border: 1px solid {RULE}; border-radius: 12px; background: {CARD}; }}
#cardTitle {{ font-size: 17px; font-weight: 500; }}
#buy {{ color: {GREEN}; }} #sell {{ color: {RED}; }}
#warn {{ color: {AMBER}; }} #block {{ color: {RED}; }}
QPushButton#place {{ background: {ACCENT_FILL}; color: white; padding: 6px 16px; border-radius: 8px; font-weight: 500; }}
QPushButton#place:disabled {{ background: {C["FILL_DISABLED"]}; }}
QPushButton#skip {{ padding: 6px 14px; }}
"""

BADGE_COLORS = {"PAPER": "#6E40C9", "DEMO": "#13796F", "LIVE": "#B42318", "OFFLINE": "#6B7280"}


def _fmt(v, digits=5):
    if v is None:
        return "-"
    return f"{v:.{digits}f}".rstrip("0").rstrip(".") if isinstance(v, float) else str(v)


class SignalCard(QFrame):
    def __init__(self, sig: dict, on_place, on_skip):
        super().__init__()
        self.setObjectName("card")
        self.sig = sig
        lay = QVBoxLayout(self)
        d = sig["direction"]
        prob = f" · model {sig['model_prob']:.0%}" if sig.get("model_prob") is not None else ""
        title = QLabel(f"{d} {sig['symbol']}  —  {STRATEGY_NAMES.get(sig['strategy'], sig['strategy'])}"
                       f"  —  score {sig['score']:.0f}{prob}")
        title.setObjectName("cardTitle")
        title.setProperty("class", "buy" if d == "BUY" else "sell")
        title.setStyleSheet(f"color: {GREEN if d == 'BUY' else RED};")
        lay.addWidget(title)

        grid = QGridLayout()
        cells = [("Entry", _fmt(sig["entry"])), ("Stop-loss", _fmt(sig["stop"])),
                 ("Take 50% at (1R)", _fmt(sig["tp1"])), ("Final target", _fmt(sig["target"])),
                 ("Lots", _fmt(sig["volume"], 2)),
                 ("Risk", "-" if sig["risk_money"] is None else
                  f"{sig['risk_money']:.2f} {sig['currency']} ({sig['risk_pct']:.2f}%)"),
                 ("Reward:risk", f"{sig['rr']:.1f} : 1")]
        for i, (k, v) in enumerate(cells):
            grid.addWidget(QLabel(f"<span style='color:gray'>{k}</span><br><b>{v}</b>"), 0 if i < 4 else 1, i % 4)
        lay.addLayout(grid)

        why = QLabel("<b>Why:</b><br>" + "<br>".join(f"• {r}" for r in sig["reasons"]))
        why.setWordWrap(True)
        lay.addWidget(why)
        conf = ", ".join(f"{k} {v:.0f}" for k, v in sig["confluence"].items() if v > 0)
        cl = QLabel(f"<span style='color:gray'>Score breakdown: {conf}</span>")
        cl.setWordWrap(True)
        lay.addWidget(cl)
        for w in sig["warnings"]:
            l = QLabel(f"⚠ {w}")
            l.setObjectName("warn")
            l.setWordWrap(True)
            lay.addWidget(l)
        for b in sig["blocked"]:
            l = QLabel(f"⛔ {b}")
            l.setObjectName("block")
            l.setWordWrap(True)
            lay.addWidget(l)

        row = QHBoxLayout()
        self.expiry = QLabel()
        row.addWidget(self.expiry)
        row.addStretch()
        skip = QPushButton("Skip")
        skip.setObjectName("skip")
        skip.clicked.connect(lambda: on_skip(sig))
        place = QPushButton("Place trade")
        place.setObjectName("place")
        place.setEnabled(bool(not sig["blocked"] and sig["volume"]))
        place.clicked.connect(lambda: on_place(sig))
        row.addWidget(skip)
        row.addWidget(place)
        lay.addLayout(row)
        self.update_expiry()

    def update_expiry(self):
        left = (datetime.fromisoformat(self.sig["expires"]) - datetime.now(timezone.utc)).total_seconds()
        m, s = divmod(max(0, int(left)), 60)
        self.expiry.setText(f"<span style='color:gray'>Expires in {m}:{s:02d}</span>")


class MainWindow(QMainWindow):
    req_connect = Signal()
    req_disconnect = Signal()
    req_tick = Signal()
    req_scan = Signal(bool)
    req_place = Signal(str)
    req_skip = Signal(str)
    req_close = Signal(int)

    def __init__(self, settings: Settings):
        super().__init__()
        self.s = settings
        self.setWindowTitle(f"{APP_NAME} {__version__}")
        self.resize(1200, 820)
        self.setStyleSheet(STYLE)
        self.real_kind = None
        self.status_data: dict = {}
        self.cards: list[SignalCard] = []
        self.pool = QThreadPool.globalInstance()

        self.worker_thread = QThread(self)
        self.worker = Worker(settings)
        self.worker.moveToThread(self.worker_thread)
        self.req_connect.connect(self.worker.connect_broker)
        self.req_disconnect.connect(self.worker.disconnect_broker)
        self.req_tick.connect(self.worker.tick)
        self.req_scan.connect(self.worker.set_scanning)
        self.req_place.connect(self.worker.place)
        self.req_skip.connect(self.worker.skip)
        self.req_close.connect(self.worker.close_position)
        self.worker.connected.connect(self.on_connected)
        self.worker.status.connect(self.on_status)
        self.worker.signals_changed.connect(self.on_signals)
        self.worker.positions.connect(self.on_positions)
        self.worker.message.connect(self.log_msg)
        self.worker.error.connect(self.on_error)
        self.worker_thread.start()

        self._build()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.req_tick.emit)
        self.ui_timer = QTimer(self)
        self.ui_timer.timeout.connect(self._update_expiries)
        self.ui_timer.start(1000)
        QTimer.singleShot(300, self.connect_mt5)

    # ================================================================= layout
    def _build(self):
        central = QWidget()
        root = QVBoxLayout(central)
        root.addLayout(self._top_bar())
        self.tabs = QTabWidget()
        self.tabs.addTab(self._signals_tab(), "Signals")
        self.tabs.addTab(self._positions_tab(), "Open trades")
        self.tabs.addTab(self._journal_tab(), "Journal")
        self.tabs.addTab(self._backtest_tab(), "Backtest")
        self.tabs.addTab(self._model_tab(), "Pattern model")
        self.tabs.addTab(self._settings_tab(), "Settings")
        self.tabs.addTab(self._help_tab(), "Help")
        root.addWidget(self.tabs, 1)
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumHeight(120)
        root.addWidget(self.log)
        self.setCentralWidget(central)

    def _top_bar(self):
        bar = QHBoxLayout()
        self.badge = QLabel("OFFLINE")
        self.badge.setObjectName("badge")
        self._set_badge("OFFLINE")
        bar.addWidget(self.badge)
        self.acct_lbl = QLabel("Not connected")
        bar.addWidget(self.acct_lbl)
        bar.addStretch()
        self.day_lbl = QLabel("")
        bar.addWidget(self.day_lbl)
        self.btn_connect = QPushButton("Connect to MT5")
        self.btn_connect.clicked.connect(self.connect_mt5)
        bar.addWidget(self.btn_connect)
        self.btn_scan = QPushButton("Start scanning")
        self.btn_scan.setCheckable(True)
        self.btn_scan.setEnabled(False)
        self.btn_scan.toggled.connect(self.toggle_scan)
        bar.addWidget(self.btn_scan)
        return bar

    def _set_badge(self, kind):
        self.badge.setText(kind)
        self.badge.setStyleSheet(f"background:{BADGE_COLORS.get(kind, '#6B7280')};")

    def _signals_tab(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        self.sig_hint = QLabel("Connect to MT5 and press <b>Start scanning</b>. Signals appear here "
                               "only when a high-quality setup forms - often just a few per day.")
        self.sig_hint.setWordWrap(True)
        lay.addWidget(self.sig_hint)
        self.sig_area = QScrollArea()
        self.sig_area.setWidgetResizable(True)
        self.sig_box = QWidget()
        self.sig_layout = QVBoxLayout(self.sig_box)
        self.sig_layout.addStretch()
        self.sig_area.setWidget(self.sig_box)
        lay.addWidget(self.sig_area, 1)
        return w

    def _positions_tab(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.addWidget(QLabel("Trades opened by TraderAssist. Stop-loss and final target sit at the broker, so "
                             "they work even if this app is closed. Partial profit, break-even and trailing "
                             "need the app running."))
        self.pos_table = QTableWidget(0, 9)
        self.pos_table.setHorizontalHeaderLabels(["Ticket", "Market", "Direction", "Lots", "Entry",
                                                  "Stop-loss", "Take-profit", "Profit", ""])
        self.pos_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        lay.addWidget(self.pos_table)
        return w

    def _journal_tab(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        row = QHBoxLayout()
        b1 = QPushButton("Open spreadsheet")
        b1.clicked.connect(lambda: self._open(self.s.journal_file()))
        b2 = QPushButton("Open folder")
        b2.clicked.connect(lambda: self._open(self.s.journal_file().parent))
        b3 = QPushButton("Refresh")
        b3.clicked.connect(self.refresh_journal)
        row.addWidget(b1)
        row.addWidget(b2)
        row.addWidget(b3)
        row.addStretch()
        lay.addLayout(row)
        self.excel_lbl = QLabel(f"Spreadsheet: {self.s.journal_file()}")
        self.excel_lbl.setWordWrap(True)
        lay.addWidget(self.excel_lbl)
        self.perf_table = QTableWidget(3, 9)
        self.perf_table.setHorizontalHeaderLabels(["Account", "Trades", "Win rate", "Net profit",
                                                   "Profit factor", "Avg R", "Max drawdown %",
                                                   "Losing streak", "Days"])
        self.perf_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.perf_table.setMaximumHeight(130)
        lay.addWidget(self.perf_table)
        lay.addWidget(QLabel("<b>Recent trades</b>"))
        self.trades_table = QTableWidget(0, 10)
        self.trades_table.setHorizontalHeaderLabels(["#", "Account", "Market", "Direction", "Strategy",
                                                     "Opened", "Status", "Exit reason", "Net", "R"])
        self.trades_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        lay.addWidget(self.trades_table, 1)
        QTimer.singleShot(500, self.refresh_journal)
        return w

    def _backtest_tab(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.addWidget(QLabel("Test the strategies on your broker's real price history, with spreads, "
                             "your commission setting and the same risk rules as live trading."))
        g = QGroupBox("Markets")
        gl = QHBoxLayout(g)
        self.bt_checks = {}
        for m in DEFAULT_MARKETS:
            c = QCheckBox(m)
            c.setChecked(m in self.s.enabled_markets)
            gl.addWidget(c)
            self.bt_checks[m] = c
        lay.addWidget(g)
        row = QHBoxLayout()
        row.addWidget(QLabel("History (months):"))
        self.bt_months = QSpinBox()
        self.bt_months.setRange(1, 36)
        self.bt_months.setValue(12)
        row.addWidget(self.bt_months)
        self.btn_bt = QPushButton("Run backtest")
        self.btn_bt.clicked.connect(lambda: self.run_backtest(False))
        row.addWidget(self.btn_bt)
        self.btn_apply_pass = QPushButton("Enable only markets that passed")
        self.btn_apply_pass.setEnabled(False)
        self.btn_apply_pass.clicked.connect(self.apply_passing)
        row.addWidget(self.btn_apply_pass)
        row.addStretch()
        lay.addLayout(row)
        self.bt_out = QTextBrowser()
        lay.addWidget(self.bt_out, 1)
        self.passing = []
        return w

    def _model_tab(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        txt = QLabel(
            "The pattern model learns from your broker's history which setups tend to reach +1R "
            "before the stop. It is tested walk-forward on data it never saw, and only switched on if "
            "it clearly beats chance. Otherwise signals use the rule-based score alone.")
        txt.setWordWrap(True)
        lay.addWidget(txt)
        self.model_status = QLabel()
        lay.addWidget(self.model_status)
        row = QHBoxLayout()
        self.btn_train = QPushButton("Train model (uses Backtest tab markets and months)")
        self.btn_train.clicked.connect(lambda: self.run_backtest(True))
        row.addWidget(self.btn_train)
        row.addStretch()
        lay.addLayout(row)
        self.train_out = QPlainTextEdit()
        self.train_out.setReadOnly(True)
        lay.addWidget(self.train_out, 1)
        self._update_model_status()
        return w

    def _update_model_status(self):
        m = self.worker.model
        if m and m.ready:
            meta = m.meta
            self.model_status.setText(f"<b>Model active</b> - trained {meta.get('trained', '')[:10]} on "
                                      f"{meta.get('samples')} setups, out-of-sample AUC "
                                      f"{meta.get('oos_auc', 0):.3f}")
        else:
            self.model_status.setText("<b>No model active</b> - signals use the rule-based score.")

    def _settings_tab(self):
        w = QWidget()
        outer = QVBoxLayout(w)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        inner = QWidget()
        lay = QVBoxLayout(inner)

        mode = QGroupBox("Trading mode")
        ml = QVBoxLayout(mode)
        self.chk_paper = QCheckBox("Paper trading - simulate orders on real MT5 prices (nothing is sent to the broker)")
        self.chk_paper.setChecked(self.s.paper_mode)
        ml.addWidget(self.chk_paper)
        ml.addWidget(QLabel("Untick to send orders to the account logged in to MT5. Demo accounts work "
                            "straight away; a real-money account asks you to confirm first."))
        lay.addWidget(mode)

        risk = QGroupBox("Risk")
        f = QFormLayout(risk)
        self.sp_risk_demo = self._dspin(self.s.risk_pct_demo, 0.1, 3.0, 0.1, "%")
        self.sp_risk_live = self._dspin(self.s.risk_pct_live, 0.1, 2.0, 0.1, "%")
        self.sp_daily = self._dspin(self.s.daily_loss_limit_pct, 0.5, 10, 0.5, "%")
        self.sp_trades = self._ispin(self.s.max_trades_per_day, 1, 30)
        self.sp_open = self._ispin(self.s.max_open_positions, 1, 10)
        self.sp_open_risk = self._dspin(self.s.max_open_risk_pct, 0.5, 10, 0.5, "%")
        self.sp_rr = self._dspin(self.s.min_rr, 1.0, 5.0, 0.1, "")
        f.addRow("Risk per trade (paper/demo)", self.sp_risk_demo)
        f.addRow("Risk per trade (live)", self.sp_risk_live)
        f.addRow("Daily loss limit", self.sp_daily)
        f.addRow("Max trades per day", self.sp_trades)
        f.addRow("Max open trades", self.sp_open)
        f.addRow("Max total open risk", self.sp_open_risk)
        f.addRow("Reward:risk target", self.sp_rr)
        lay.addWidget(risk)

        sig = QGroupBox("Signals and trade management")
        f2 = QFormLayout(sig)
        self.sp_score = self._dspin(self.s.min_score, 0, 100, 5, "")
        self.cb_tf = QComboBox()
        self.cb_tf.addItems(["M5", "M15", "M30", "H1"])
        self.cb_tf.setCurrentText(self.s.entry_timeframe)
        self.chk_news = QCheckBox("Block new trades around high-impact news")
        self.chk_news.setChecked(self.s.news_filter)
        self.sp_partial = self._dspin(self.s.partial_close_fraction * 100, 0, 90, 10, "%")
        self.chk_be = QCheckBox("Move stop to break-even after 1R")
        self.chk_be.setChecked(self.s.move_to_breakeven)
        self.chk_dayend = QCheckBox("Close all trades at day end")
        self.chk_dayend.setChecked(self.s.day_end_close)
        self.te_dayend = QTimeEdit()
        hh, mm = (int(x) for x in self.s.day_end_time_ny.split(":"))
        from PySide6.QtCore import QTime
        self.te_dayend.setTime(QTime(hh, mm))
        self.te_dayend.setDisplayFormat("HH:mm")
        self.sp_comm = self._dspin(self.s.commission_per_lot, 0, 50, 0.5, "")
        f2.addRow("Minimum signal score (0-100)", self.sp_score)
        f2.addRow("Entry timeframe", self.cb_tf)
        f2.addRow(self.chk_news)
        f2.addRow("Close at 1R (partial profit)", self.sp_partial)
        f2.addRow(self.chk_be)
        f2.addRow(self.chk_dayend)
        f2.addRow("Day end (New York time)", self.te_dayend)
        f2.addRow("Commission per lot, round turn (backtests)", self.sp_comm)
        lay.addWidget(sig)

        mk = QGroupBox("Markets (tick to trade; broker name only if it isn't found automatically)")
        g = QGridLayout(mk)
        self.mk_checks, self.mk_names = {}, {}
        for i, m in enumerate(DEFAULT_MARKETS):
            c = QCheckBox(m)
            c.setChecked(m in self.s.enabled_markets)
            e = QLineEdit(self.s.symbol_overrides.get(m, ""))
            e.setPlaceholderText("auto")
            g.addWidget(c, i // 2, (i % 2) * 2)
            g.addWidget(e, i // 2, (i % 2) * 2 + 1)
            self.mk_checks[m], self.mk_names[m] = c, e
        lay.addWidget(mk)

        btn = QPushButton("Save settings")
        btn.clicked.connect(self.save_settings_clicked)
        lay.addWidget(btn)
        lay.addStretch()
        scroll.setWidget(inner)
        outer.addWidget(scroll)
        return w

    def _help_tab(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        tb = QTextBrowser()
        tb.setOpenExternalLinks(True)
        tb.setHtml(f"""
        <h2>{APP_NAME} {__version__}</h2>
        <h3>Getting started</h3>
        <ol>
        <li>Install MetaTrader 5 from your broker (HFM: Platforms &rarr; MT5) and log in to a <b>demo</b> account.</li>
        <li>In MT5, click <b>Algo Trading</b> in the toolbar so it turns green (needed to send orders).</li>
        <li>Open {APP_NAME} and click <b>Connect to MT5</b>. It starts in <b>Paper</b> mode.</li>
        <li>Run a <b>Backtest</b> to see how the strategy did on your broker's prices.</li>
        <li>Press <b>Start scanning</b>. When a signal appears, read why, then <b>Place trade</b> or <b>Skip</b>.</li>
        <li>Every trade is recorded in the Excel journal (Journal tab &rarr; Open spreadsheet).</li>
        </ol>
        <h3>Research results - read this first</h3>
        <p>On 4 years of HFM prices, 480 combinations of strategies, timeframes, exits and markets
        were tested. <b>None showed a proven edge after costs.</b> The default H1 trend breakout
        (NAS100, gold, US30) was about break-even; the M15 session strategies lost clearly.
        Treat every signal as an experiment and use Paper or demo mode.</p>
        <h3>How the tool decides</h3>
        <p>The default strategy looks for a close beyond the 20-bar high/low on H1 in the direction of
        the H4 trend: stop 2x ATR, target 3R, closed at day end. Each setup is shown with a score
        (trend, regime, key levels, timing, momentum, activity, reward:risk, room to target) for
        information. High-impact news blocks new trades.</p>
        <h3>Risk rules</h3>
        <p>Fixed % risk per trade, lot size rounded down, daily loss limit, max trades per day, max open
        trades and total open risk, correlation check, half size after a losing streak. Stop-loss and
        target sit at the broker; everything is closed at day end.</p>
        <p>Log files: {app_dir()}</p>
        """)
        lay.addWidget(tb)
        row = QHBoxLayout()
        b = QPushButton("Check for updates")
        b.clicked.connect(self.check_updates)
        row.addWidget(b)
        b2 = QPushButton("Open log folder")
        b2.clicked.connect(lambda: self._open(app_dir()))
        row.addWidget(b2)
        row.addStretch()
        lay.addLayout(row)
        return w

    @staticmethod
    def _dspin(v, lo, hi, step, suffix):
        s = QDoubleSpinBox()
        s.setRange(lo, hi)
        s.setSingleStep(step)
        s.setDecimals(2 if step < 1 else 1)
        s.setValue(v)
        if suffix:
            s.setSuffix(" " + suffix)
        return s

    @staticmethod
    def _ispin(v, lo, hi):
        s = QSpinBox()
        s.setRange(lo, hi)
        s.setValue(v)
        return s

    # ================================================================= actions
    def log_msg(self, m: str):
        self.log.appendPlainText(m if m[:2].isdigit() else f"{datetime.now():%H:%M:%S}  {m}")

    def on_error(self, m: str):
        self.log_msg("ERROR: " + m)
        QMessageBox.warning(self, APP_NAME, m)

    def _open(self, path):
        if os.path.exists(path):
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))
        else:
            QMessageBox.information(self, APP_NAME, f"Not created yet:\n{path}")

    def connect_mt5(self):
        self.btn_connect.setEnabled(False)
        self.btn_connect.setText("Connecting...")
        self.req_connect.emit()

    def on_connected(self, info: dict):
        self.btn_connect.setEnabled(True)
        if not info["ok"]:
            self.btn_connect.setText("Connect to MT5")
            self._set_badge("OFFLINE")
            self.acct_lbl.setText("Not connected")
            self.log_msg(info["error"])
            self.sig_hint.setText(
                "<b>MetaTrader 5 not connected.</b> Install MT5 from your broker, log in to your "
                f"account, keep it open, then click <b>Connect to MT5</b>.<br><i>{info['error']}</i>")
            return
        self.real_kind = info["real_kind"]
        if self.real_kind == "LIVE" and not self.s.paper_mode and not self.s.live_unlocked:
            # Logged in to a real account but live trading was never unlocked: fall back to paper.
            self.s.paper_mode = True
            self.chk_paper.setChecked(True)
            save_settings(self.s)
            self.log_msg("Real-money account detected: staying in Paper mode until you enable live trading in Settings.")
            self.req_disconnect.emit()
            QTimer.singleShot(200, self.req_connect.emit)
            return
        self.btn_connect.setText("Reconnect")
        self.btn_scan.setEnabled(True)
        found = ", ".join(f"{m}={s}" for m, s in info["symbols"].items())
        self.log_msg(f"Connected to {info['company']} ({info['server']}). Markets: {found}")
        if info["missing"]:
            self.log_msg("Not found: " + ", ".join(info["missing"]) + " (set names in Settings)")
        self.sig_hint.setText("Connected. Press <b>Start scanning</b>. Signals appear only when a "
                              "high-quality setup forms - often just a few per day.")
        self.timer.start(5000)

    def toggle_scan(self, on: bool):
        self.btn_scan.setText("Stop scanning" if on else "Start scanning")
        self.req_scan.emit(on)

    def on_status(self, st: dict):
        self.status_data = st
        self._set_badge(st["kind"])
        self.acct_lbl.setText(f"#{st['login']} {st['server']}   Balance {st['balance']:.2f} {st['currency']}"
                              f"   Equity {st['equity']:.2f}")
        limit = st["day_start"] * st["daily_limit_pct"] / 100
        self.day_lbl.setText(f"Today {st['realized_today']:+.2f} (limit -{limit:.2f})  ·  "
                             f"{st['trades_today']} trades  ·  News: {st['news']}  ·  "
                             f"Model: {'on' if st['model'] else 'off'}")
        if st.get("excel_error"):
            self.excel_lbl.setText(f"⚠ {st['excel_error']}")
        else:
            self.excel_lbl.setText(f"Spreadsheet: {self.s.journal_file()}")

    def on_signals(self, sigs: list):
        for c in self.cards:
            c.setParent(None)
            c.deleteLater()
        self.cards = []
        for sig in sorted(sigs, key=lambda x: -x["score"]):
            card = SignalCard(sig, self.place_clicked, self.skip_clicked)
            self.sig_layout.insertWidget(self.sig_layout.count() - 1, card)
            self.cards.append(card)
        n = len(sigs)
        self.tabs.setTabText(0, f"Signals ({n})" if n else "Signals")

    def _update_expiries(self):
        for c in self.cards:
            c.update_expiry()

    def place_clicked(self, sig: dict):
        if self.status_data.get("kind") == "LIVE" and not confirm_live_order(self, sig):
            return
        self.req_place.emit(sig["key"])

    def skip_clicked(self, sig: dict):
        self.req_skip.emit(sig["key"])

    def on_positions(self, pos: list):
        t = self.pos_table
        t.setRowCount(len(pos))
        for r, p in enumerate(pos):
            vals = [p["ticket"], p["symbol"], p["direction"], p["volume"], p["open_price"], p["sl"],
                    p["tp"], f"{p['profit']:.2f}"]
            for c, v in enumerate(vals):
                t.setItem(r, c, QTableWidgetItem(str(v)))
            b = QPushButton("Close")
            b.clicked.connect(lambda _, tk=p["ticket"], sym=p["symbol"]: self.close_clicked(tk, sym))
            t.setCellWidget(r, 8, b)
        self.tabs.setTabText(1, f"Open trades ({len(pos)})" if pos else "Open trades")

    def close_clicked(self, ticket: int, symbol: str):
        if QMessageBox.question(self, APP_NAME, f"Close {symbol} position {ticket} now at market?") \
                == QMessageBox.Yes:
            self.req_close.emit(ticket)

    def refresh_journal(self):
        j = self.worker.journal
        for r, kind in enumerate(("PAPER", "DEMO", "LIVE")):
            p = j.performance(kind)
            vals = [kind, p["trades"], f"{p['win_rate']:.0f}%", f"{p['net_profit']:+.2f}",
                    fmt_pf(p["profit_factor"]), f"{p['avg_r']:+.2f}", f"{p['max_drawdown_pct']:.1f}",
                    p["longest_losing_streak"], p["days"]]
            for c, v in enumerate(vals):
                self.perf_table.setItem(r, c, QTableWidgetItem(str(v)))
        df = j.trades().tail(100).iloc[::-1]
        t = self.trades_table
        t.setRowCount(len(df))
        for r, (_, x) in enumerate(df.iterrows()):
            vals = [x.id, x.account_kind, x.symbol, x.direction, STRATEGY_NAMES.get(x.strategy, x.strategy),
                    str(x.open_time)[:16].replace("T", " "), x.status, x.exit_reason or "",
                    "" if x.status != "CLOSED" else f"{x.net:+.2f}",
                    "" if x.status != "CLOSED" else f"{x.r_multiple:+.2f}"]
            for c, v in enumerate(vals):
                t.setItem(r, c, QTableWidgetItem(str(v)))

    # ---------------------------------------------------------------- backtest / train
    def run_backtest(self, train: bool):
        if self.worker.mt5 is None or not self.worker.mt5.connected:
            QMessageBox.information(self, APP_NAME, "Connect to MT5 first - the backtest uses your "
                                                    "broker's price history.")
            return
        markets = [m for m, c in self.bt_checks.items() if c.isChecked()]
        if not markets:
            return
        self.btn_bt.setEnabled(False)
        self.btn_train.setEnabled(False)
        out = self.train_out if train else self.bt_out
        out.clear()
        job = BacktestJob(self.worker.mt5, self.s, markets, self.bt_months.value(),
                          dict(self.s.symbol_overrides), train_model=train)
        job.signals.progress.connect(lambda m: (out.append(m) if hasattr(out, "append")
                                                else out.appendPlainText(m)))
        job.signals.done.connect(lambda res: self.on_backtest_done(res, train))
        job.signals.failed.connect(self.on_backtest_failed)
        self.pool.start(job)

    def on_backtest_failed(self, msg):
        self.btn_bt.setEnabled(True)
        self.btn_train.setEnabled(True)
        QMessageBox.warning(self, APP_NAME, f"Backtest failed:\n{msg}")

    def on_backtest_done(self, res: dict, train: bool):
        self.btn_bt.setEnabled(True)
        self.btn_train.setEnabled(True)
        if train:
            self.train_out.appendPlainText("\n" + res.get("train_text", ""))
            self.worker.reload_model()
            self._update_model_status()
        rep = res["report"]
        o = rep["overall"]
        html = [f"<h3>Backtest {res['start']:%Y-%m-%d} to {res['end']:%Y-%m-%d}</h3>",
                f"<p>Setups found: {res['trades_all']} · Trades taken after score filter and risk rules: "
                f"<b>{o['trades']}</b></p>",
                f"<p>Win rate <b>{o['win_rate']:.1f}%</b> · Profit factor <b>{fmt_pf(o['profit_factor'])}</b> · "
                f"Average <b>{o['avg_r']:+.2f}R</b> · Return <b>{o.get('return_pct', 0):+.1f}%</b> on 10,000 · "
                f"Max drawdown <b>{o['max_drawdown_pct']:.1f}%</b> · Longest losing streak "
                f"{o['longest_losing_streak']}</p>"]

        def table(title, d):
            rows = "".join(f"<tr><td>{STRATEGY_NAMES.get(k, k)}</td><td>{v['trades']}</td>"
                           f"<td>{v['win_rate']:.0f}%</td><td>{fmt_pf(v['profit_factor'])}</td>"
                           f"<td>{v['avg_r']:+.2f}</td><td>{v['net_profit']:+.0f}</td></tr>"
                           for k, v in d.items())
            return (f"<h4>{title}</h4><table border=1 cellpadding=4 cellspacing=0><tr><th></th>"
                    "<th>Trades</th><th>Win rate</th><th>Profit factor</th><th>Avg R</th><th>Net</th>"
                    f"</tr>{rows}</table>")

        html.append(table("By market", rep["by_market"]))
        html.append(table("By strategy", rep["by_strategy"]))
        self.passing = res["passing"]
        html.append(f"<p><b>Markets that passed</b> (30+ trades, profit factor 1.2+, positive average R): "
                    f"{', '.join(self.passing) or 'none'}</p>")
        html.append("<p style='color:gray'>Backtests include spreads and your commission setting, but not "
                    "news events or slippage beyond your setting. Real results are usually worse. Use demo "
                    "trading to confirm.</p>")
        self.bt_out.setHtml("".join(html))
        self.btn_apply_pass.setEnabled(bool(self.passing))
        if train:
            self.tabs.setCurrentIndex(4)

    def apply_passing(self):
        for m, c in self.mk_checks.items():
            c.setChecked(m in self.passing)
        self.save_settings_clicked()

    # ---------------------------------------------------------------- settings
    def save_settings_clicked(self):
        s = self.s
        want_paper = self.chk_paper.isChecked()
        if not want_paper and self.real_kind == "LIVE" and not s.live_unlocked:
            j = self.worker.journal
            dlg = LiveUnlockDialog(j.performance("DEMO"), j.performance("PAPER"), self)
            if dlg.exec() != LiveUnlockDialog.Accepted:
                self.chk_paper.setChecked(True)
                want_paper = True
            else:
                s.live_unlocked = True
        if want_paper:
            s.live_unlocked = False if self.real_kind == "LIVE" else s.live_unlocked
        mode_changed = want_paper != s.paper_mode
        s.paper_mode = want_paper
        s.risk_pct_demo = self.sp_risk_demo.value()
        s.risk_pct_live = self.sp_risk_live.value()
        s.daily_loss_limit_pct = self.sp_daily.value()
        s.max_trades_per_day = self.sp_trades.value()
        s.max_open_positions = self.sp_open.value()
        s.max_open_risk_pct = self.sp_open_risk.value()
        s.min_rr = self.sp_rr.value()
        s.min_score = self.sp_score.value()
        s.entry_timeframe = self.cb_tf.currentText()
        s.news_filter = self.chk_news.isChecked()
        self.worker.news.enabled = s.news_filter
        s.partial_close_fraction = self.sp_partial.value() / 100
        s.move_to_breakeven = self.chk_be.isChecked()
        s.day_end_close = self.chk_dayend.isChecked()
        s.day_end_time_ny = self.te_dayend.time().toString("HH:mm")
        s.commission_per_lot = self.sp_comm.value()
        s.enabled_markets = [m for m, c in self.mk_checks.items() if c.isChecked()]
        s.symbol_overrides = {m: e.text().strip() for m, e in self.mk_names.items() if e.text().strip()}
        for m, c in self.bt_checks.items():
            c.setChecked(m in s.enabled_markets)
        fixes = s.validate()
        save_settings(s)
        self.log_msg("Settings saved." + (f" Adjusted: {', '.join(fixes)}" if fixes else ""))
        if self.worker.engine is not None:
            # reconnect so market list / mode changes take effect
            self.btn_scan.setChecked(False)
            self.req_disconnect.emit()
            self.req_connect.emit()
            if mode_changed:
                self.log_msg("Trading mode changed: " + ("PAPER" if s.paper_mode else "MT5 account"))

    def check_updates(self):
        msg = check_for_update()
        QMessageBox.information(self, APP_NAME, msg)

    def closeEvent(self, e):
        open_n = self.pos_table.rowCount()
        if open_n:
            r = QMessageBox.question(
                self, APP_NAME, f"You have {open_n} open trade(s). Their stop-loss and target stay at the "
                "broker, but partial profit, break-even and trailing stop only work while the app runs.\n\n"
                "Quit anyway?")
            if r != QMessageBox.Yes:
                e.ignore()
                return
        self.timer.stop()
        self.req_disconnect.emit()
        self.worker_thread.quit()
        self.worker_thread.wait(3000)
        e.accept()
