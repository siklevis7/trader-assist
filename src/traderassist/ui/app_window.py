"""The one app window: a menu on the left, the chosen page on the right."""
from __future__ import annotations

import logging

from PySide6.QtCore import QEvent, Qt, QTimer
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (QApplication, QButtonGroup, QCheckBox, QDialog, QDialogButtonBox, QHBoxLayout,
                               QLabel, QMainWindow, QProgressBar, QPushButton, QScrollArea, QStackedWidget,
                               QVBoxLayout, QWidget)

from .. import APP_NAME, __version__
from ..config import save_settings
from . import procpool
from .app_state import AppState
from .common import DARK, RED, STYLE, Job, Prefs, label, rich_browser
from .pages.help_page import HelpPage
from .pages.home import HomePage
from .pages.markets_page import MarketsPage
from .pages.mt5_page import MT5Page
from .pages.strategies_page import StrategiesPage
from .pages.today import TodayPage
from .pages.verdicts_page import VerdictsPage
from .pages.whatif_page import WhatIfPage

log = logging.getLogger(__name__)

# (key, menu text, page class, menu section)
PAGES = [
    ("home", "Home", HomePage, "Every day"),
    ("today", "What to do today", TodayPage, "Every day"),
    ("whatif", "What if I had started on...?", WhatIfPage, "Every day"),
    ("verdicts", "Which strategies work?", VerdictsPage, "Every day"),
    ("strategies", "Strategies explained", StrategiesPage, "Learn"),
    ("markets", "Markets", MarketsPage, "Learn"),
    ("help", "Help && glossary", HelpPage, "Learn"),        # "&&" shows a single "&" on a button
    ("mt5", "Trade with MetaTrader 5", MT5Page, "Optional"),
]
TITLES = {k: t.replace("&&", "&") for k, t, _, _ in PAGES}

WELCOME = """
<h1>Before you start</h1>
<p>TraderAssist follows well-known trading strategies on 201 markets using each day's prices. It does three
things:</p>
<ol>
<li><b>What to do today</b>: what each strategy says to do now (buy, sell, close or wait), with the price and the
stop loss to use.</li>
<li><b>What if I had started on...?</b>: how much money you would have today if you had followed a strategy
exactly from any date you choose.</li>
<li><b>Which strategies work?</b>: an honest scorecard of which strategies have made money after costs.</li>
</ol>
<p>You do <b>not</b> need MetaTrader 5 or any other program. The app downloads the prices itself (internet
needed). You place trades yourself, in the HFM app.</p>
<h2>The risks</h2>
<ul>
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
        self.resize(760, 700)
        self.setStyleSheet(STYLE)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 24, 24, 20)
        lay.setSpacing(16)
        tb = rich_browser(WELCOME)
        lay.addWidget(tb)
        self.chk = QCheckBox("I have read this. I understand the risks and that I am responsible for my own trades.")
        lay.addWidget(self.chk)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        ok = bb.button(QDialogButtonBox.Ok)
        ok.setText("Start using TraderAssist")
        ok.setObjectName("bigButton")
        ok.setEnabled(False)
        quit_b = bb.button(QDialogButtonBox.Cancel)
        quit_b.setText("Quit")
        quit_b.setObjectName("plainButton")
        self.chk.toggled.connect(ok.setEnabled)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)


class AppWindow(QMainWindow):
    def __init__(self, settings):
        super().__init__()
        self.setWindowTitle(f"{APP_NAME} {__version__}")
        self.setMinimumSize(720, 460)
        scr = QApplication.primaryScreen()
        if scr is not None:                      # fit the screen (a laptop at 125% is only about 1090 x 610)
            av = scr.availableGeometry()
            self.resize(min(1360, av.width() - 40), min(900, av.height() - 40))
        else:
            self.resize(1280, 800)
        self.setStyleSheet(STYLE)
        self.state = AppState(settings)
        self.history: list[str] = []
        self.current: str | None = None

        central = QWidget()
        root = QHBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # ---- sidebar
        side = QWidget()
        side.setObjectName("sidebar")
        side.setAttribute(Qt.WA_StyledBackground, True)
        sl = QVBoxLayout(side)
        sl.setContentsMargins(12, 20, 12, 12)
        sl.setSpacing(2)
        brand = QLabel(APP_NAME)
        brand.setObjectName("brand")
        sl.addWidget(brand)
        sl.addSpacing(2)
        meta = QLabel(f"version {__version__}")
        meta.setObjectName("brandMeta")
        sl.addWidget(meta)
        self.buttons: dict[str, QPushButton] = {}
        group = QButtonGroup(self)
        group.setExclusive(True)
        section = None
        for n, (key, title, _, sec) in enumerate(PAGES, 1):
            if sec != section:
                section = sec
                sl.addSpacing(16)
                lb = QLabel(sec)
                lb.setObjectName("navSection")
                sl.addWidget(lb)
                sl.addSpacing(4)
            b = QPushButton(title)
            b.setCheckable(True)
            b.setCursor(Qt.PointingHandCursor)
            b.setToolTip(f"Shortcut: Ctrl+{n}")
            b.clicked.connect(lambda _=False, k=key: self.show_page(k))
            group.addButton(b)
            sl.addWidget(b)
            self.buttons[key] = b
            sc = QShortcut(QKeySequence(f"Ctrl+{n}"), self)
            sc.activated.connect(lambda k=key: self.show_page(k))
        sl.addStretch()
        self.side_status = label("", "sideStatus")
        sl.addWidget(self.side_status)
        sl.addSpacing(8)
        self.side_bar = QProgressBar()
        self.side_bar.setTextVisible(False)
        self.side_bar.hide()
        bar_row = QHBoxLayout()
        bar_row.setContentsMargins(12, 0, 12, 0)
        bar_row.addWidget(self.side_bar)
        sl.addLayout(bar_row)
        sl.addSpacing(12)
        self.theme_btn = QPushButton("Switch to the light look" if DARK else "Switch to the dark look")
        self.theme_btn.setObjectName("themeLink")
        self.theme_btn.setCursor(Qt.PointingHandCursor)
        self.theme_btn.setToolTip("Changes the colours of the whole app. TraderAssist restarts to apply it.")
        self.theme_btn.clicked.connect(self.switch_theme)
        sl.addWidget(self.theme_btn)
        sl.addSpacing(8)
        note = QLabel("Not financial advice.\nPractise on a demo account first.")
        note.setObjectName("sideNote")
        sl.addWidget(note)
        # the menu scrolls by itself if the screen is very short, so nothing in it is ever cut off
        side_scroll = QScrollArea()
        side_scroll.setObjectName("sideScroll")
        side_scroll.setWidget(side)
        side_scroll.setWidgetResizable(True)
        side_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        side_scroll.setFixedWidth(236)
        root.addWidget(side_scroll)

        # ---- content: back link + pages
        content = QWidget()
        content.setObjectName("content")
        cl = QVBoxLayout(content)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(0)
        self.back = QPushButton("")
        self.back.setObjectName("backLink")
        self.back.setCursor(Qt.PointingHandCursor)
        self.back.setToolTip("Go back to the previous page (Alt+Left)")
        self.back.clicked.connect(self.go_back)
        back_row = QHBoxLayout()
        back_row.setContentsMargins(40, 16, 40, 0)
        back_row.addWidget(self.back)
        back_row.addStretch()
        self.back_box = QWidget()
        self.back_box.setLayout(back_row)
        self.back_box.hide()
        cl.addWidget(self.back_box)
        self.stack = QStackedWidget()
        cl.addWidget(self.stack, 1)
        root.addWidget(content, 1)
        self.setCentralWidget(central)
        self.pages: dict[str, QWidget] = {}
        QShortcut(QKeySequence("Alt+Left"), self).activated.connect(self.go_back)
        QShortcut(QKeySequence(QKeySequence.Back), self).activated.connect(self.go_back)

        self.state.go.connect(self.show_page)
        self.state.busy.connect(self.on_busy)
        self.state.idle.connect(self.on_idle)
        self.state.summary_changed.connect(self.on_idle_text)
        self.show_page("home", record=False)
        self.on_idle_text()

        QTimer.singleShot(400, self.state.refresh)          # fresh prices on opening (if old)
        QTimer.singleShot(1200, procpool.warm_up)          # start the helper processes early
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.state.refresh)       # and every hour it re-checks
        self.timer.start(60 * 60 * 1000)
        self.minute = QTimer(self)
        self.minute.timeout.connect(self.on_idle_text)       # keeps "updated 5 minutes ago" true
        self.minute.start(60 * 1000)

    # ------------------------------------------------------------------ pages
    def page(self, key: str) -> QWidget:
        """Pages are built the first time they are opened, so the app starts quickly."""
        if key not in self.pages:
            cls = next(c for k, _, c, _ in PAGES if k == key)
            page = cls(self.state)
            if isinstance(page, QScrollArea):       # pages fit the width; sideways only on a tiny window
                page.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
                page.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOn)
            self.pages[key] = page
            self.stack.addWidget(page)
        return self.pages[key]

    def show_page(self, key: str, arg=None, record: bool = True):
        if record and self.current and self.current != key:
            self.history.append(self.current)
            del self.history[:-30]
        page = self.page(key)
        self.current = key
        self.buttons[key].setChecked(True)
        self.stack.setCurrentWidget(page)
        if hasattr(page, "verticalScrollBar") and arg is None and record:
            page.verticalScrollBar().setValue(0)
        if self.history:
            self.back.setText(f"\u2190  Back to {TITLES[self.history[-1]]}")
        self.back_box.setVisible(bool(self.history))
        if hasattr(page, "on_show"):
            try:
                page.on_show(arg) if key != "home" else page.on_show()
            except Exception:
                log.error("page %s failed to show", key, exc_info=True)

    def go_back(self):
        if self.history:
            self.show_page(self.history.pop(), record=False)

    def mousePressEvent(self, e):
        if e.button() == Qt.BackButton:          # the 'back' side button on many mice
            self.go_back()
            return
        super().mousePressEvent(e)

    # ------------------------------------------------------------------ status in the sidebar
    def on_busy(self, msg, done, total):
        self.side_status.setText(msg)
        self.side_bar.setMaximum(max(total, 0))
        self.side_bar.setValue(done)
        self.side_bar.show()

    def on_idle(self, msg):
        self.side_bar.hide()
        self.on_idle_text(msg)

    def on_idle_text(self, msg: str = ""):
        if self.state.is_busy:
            return
        txt = self.state.short_status()
        if self.state.last_error:
            txt = f"<span style='color:{RED}'>Could not update prices.</span> " + txt
        self.side_status.setText(txt)
        self.side_status.setToolTip(self.state.updated_text() + ("\n" + self.state.last_error
                                                                 if self.state.last_error else ""))

    def switch_theme(self):
        """Saves the other look and restarts the app with it (every colour is set when the app starts)."""
        import sys
        from PySide6.QtCore import QProcess
        self.state.prefs.set("theme", "light" if DARK else "dark")
        if getattr(sys, "frozen", False):
            QProcess.startDetached(sys.executable, [])
        else:
            QProcess.startDetached(sys.executable, ["-m", "traderassist.app"])
        self.close()

    def closeEvent(self, e):
        if "mt5" in self.pages and not self.pages["mt5"].can_close():
            e.ignore()
            return
        self.timer.stop()
        self.minute.stop()
        Job.stop_all()
        procpool.shutdown()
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
