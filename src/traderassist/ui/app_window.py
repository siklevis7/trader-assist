"""The one app window: a menu on the left, the chosen page on the right."""
from __future__ import annotations

import logging

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QDialog, QDialogButtonBox, QHBoxLayout, QLabel,
                               QMainWindow, QProgressBar, QPushButton, QStackedWidget, QStatusBar, QTextBrowser,
                               QVBoxLayout, QWidget)

from .. import APP_NAME, __version__
from ..config import save_settings
from .app_state import AppState
from .common import STYLE, Job, Prefs
from .pages.help_page import HelpPage
from .pages.home import HomePage
from .pages.markets_page import MarketsPage
from .pages.mt5_page import MT5Page
from .pages.strategies_page import StrategiesPage
from .pages.today import TodayPage
from .pages.verdicts_page import VerdictsPage
from .pages.whatif_page import WhatIfPage

log = logging.getLogger(__name__)

PAGES = [
    ("home", "Home", HomePage),
    ("today", "What to do today", TodayPage),
    ("whatif", "What if I had started on...?", WhatIfPage),
    ("verdicts", "Which strategies work?", VerdictsPage),
    ("strategies", "Strategies explained", StrategiesPage),
    ("markets", "Markets", MarketsPage),
    ("mt5", "Trade with MT5 (optional)", MT5Page),
    ("help", "Help && glossary", HelpPage),       # "&&" shows a single "&" on a button
]

WELCOME = """
<h1>Welcome to TraderAssist</h1>
<p style='font-size:12pt'>TraderAssist follows well-known trading strategies on 201 markets using each day's prices.
It does three things:</p>
<ol style='font-size:12pt'>
<li><b>What to do today</b> - tells you exactly what each strategy says to do now: buy, sell, close or wait, with
the price and the stop loss to use.</li>
<li><b>What if I had started on...?</b> - shows how much money you would have today if you had followed a strategy
exactly from any date you choose.</li>
<li><b>Which strategies work?</b> - an honest scorecard of which strategies have made money after costs.</li>
</ol>
<p style='font-size:12pt'>You do <b>not</b> need MetaTrader 5 or any other program. The app downloads the prices
itself (internet needed). You place trades yourself, in the HFM app.</p>
<h2>Please read: the risks</h2>
<ul style='font-size:11pt'>
<li><b>Trading is risky.</b> Most people who trade forex, gold, indices and crypto with leverage lose money. You can
lose money quickly.</li>
<li>TraderAssist is a free tool, <b>not financial advice</b>. Its authors are not licensed advisers.</li>
<li>Results from the past <b>do not guarantee</b> future results. A strategy that made money before can lose money
next.</li>
<li>Start on a free <b>demo account</b> (pretend money). Only use real money you can afford to lose.</li>
<li>TraderAssist never asks for your broker password and never places a trade without your click.</li>
</ul>
"""


class WelcomeDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"Welcome to {APP_NAME}")
        self.resize(760, 680)
        self.setStyleSheet(STYLE)
        lay = QVBoxLayout(self)
        tb = QTextBrowser()
        tb.setHtml(WELCOME)
        tb.setStyleSheet("QTextBrowser { background: white; border: none; padding: 10px; }")
        lay.addWidget(tb)
        self.chk = QCheckBox("I have read this. I understand the risks and that I am responsible for my own trades.")
        lay.addWidget(self.chk)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        ok = bb.button(QDialogButtonBox.Ok)
        ok.setText("Start using TraderAssist")
        ok.setObjectName("bigButton")
        ok.setEnabled(False)
        bb.button(QDialogButtonBox.Cancel).setText("Quit")
        self.chk.toggled.connect(ok.setEnabled)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)


class AppWindow(QMainWindow):
    def __init__(self, settings):
        super().__init__()
        self.setWindowTitle(f"{APP_NAME} {__version__}")
        self.resize(1320, 880)
        self.setMinimumSize(1000, 680)
        self.setStyleSheet(STYLE)
        self.state = AppState(settings)

        central = QWidget()
        root = QHBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        side = QWidget()
        side.setObjectName("sidebar")
        side.setFixedWidth(270)
        sl = QVBoxLayout(side)
        sl.setContentsMargins(0, 0, 0, 12)
        sl.setSpacing(0)
        t = QLabel(APP_NAME)
        t.setObjectName("appTitle")
        sl.addWidget(t)
        s = QLabel(f"Version {__version__} - free daily strategy guide")
        s.setObjectName("appSub")
        sl.addWidget(s)
        self.stack = QStackedWidget()
        self.buttons: dict[str, QPushButton] = {}
        self.pages: dict[str, QWidget] = {}
        group = QButtonGroup(self)
        group.setExclusive(True)
        for key, title, cls in PAGES:
            b = QPushButton(title)
            b.setCheckable(True)
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(lambda _=False, k=key: self.show_page(k))
            group.addButton(b)
            sl.addWidget(b)
            self.buttons[key] = b
            page = cls(self.state)
            self.pages[key] = page
            self.stack.addWidget(page)
        sl.addStretch()
        note = QLabel("Not financial advice.\nPractise on a demo account first.")
        note.setStyleSheet("color:#93A1B0; font-size:9pt; padding: 0 18px;")
        sl.addWidget(note)
        root.addWidget(side)
        root.addWidget(self.stack, 1)
        self.setCentralWidget(central)

        sb = QStatusBar()
        self.status_lbl = QLabel("")
        self.status_bar = QProgressBar()
        self.status_bar.setMaximumWidth(260)
        self.status_bar.hide()
        sb.addWidget(self.status_lbl, 1)
        sb.addPermanentWidget(self.status_bar)
        self.setStatusBar(sb)

        self.state.go.connect(self.show_page)
        self.state.busy.connect(self.on_busy)
        self.state.idle.connect(self.on_idle)
        self.state.summary_changed.connect(self.on_idle_text)
        self.show_page("home")
        self.on_idle_text()

        QTimer.singleShot(500, self.state.refresh)          # fresh prices on opening (if old)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.state.refresh)       # and every hour it re-checks
        self.timer.start(60 * 60 * 1000)

    def show_page(self, key: str, arg=None):
        page = self.pages[key]
        self.buttons[key].setChecked(True)
        self.stack.setCurrentWidget(page)
        if hasattr(page, "on_show"):
            try:
                page.on_show(arg) if key != "home" else page.on_show()
            except Exception:
                log.error("page %s failed to show", key, exc_info=True)

    def on_busy(self, msg, done, total):
        self.status_lbl.setText(msg)
        self.status_bar.setMaximum(max(total, 0))
        self.status_bar.setValue(done)
        self.status_bar.show()

    def on_idle(self, msg):
        self.status_bar.hide()
        self.on_idle_text(msg)

    def on_idle_text(self, msg: str = ""):
        nd = self.state.newest_day()
        txt = self.state.updated_text()
        if nd is not None:
            txt += f"  Newest completed trading day: {nd:%a %d %b %Y}."
        if self.state.last_error:
            txt = "Could not update prices: " + self.state.last_error + "  " + txt
        self.status_lbl.setText(txt)

    def closeEvent(self, e):
        if not self.pages["mt5"].can_close():
            e.ignore()
            return
        self.timer.stop()
        self.status_lbl.setText("Closing...")
        Job.stop_all()
        e.accept()


def ensure_welcome(settings) -> bool:
    """Shows the welcome + risk screen the first time this version's app is opened."""
    prefs = Prefs()
    if prefs.get("welcome_accepted"):
        return True
    if WelcomeDialog().exec() != QDialog.Accepted:
        return False
    prefs.set("welcome_accepted", True)
    settings.disclaimer_accepted = True
    save_settings(settings)
    return True
