"""Markets: every market the app follows, its latest price, and a star to add it to 'My markets'."""
from __future__ import annotations

import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
                               QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from ...daily import data
from ...daily.markets import CLASS_NAMES, MARKETS
from ...daily.strategies import _p
from ..common import Job, color_for, heading_row, label, page_widget

COLS = ["★", "Market", "Type", "Name in the HFM app", "Latest price", "Change on the day", "Price date"]


class MarketsPage(QWidget):
    def __init__(self, state):
        super().__init__()
        self.state = state
        w, lay = page_widget()
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(w)
        lay.addLayout(heading_row(
            "Markets", "About markets",
            "<p>A <b>market</b> is anything you can trade: gold, oil, a currency pair such as EUR/USD (euro against "
            "US dollar), a stock index such as the S&amp;P 500 (the 500 biggest US companies), Bitcoin, or one "
            "company's shares such as Apple.</p><p><b>Name in the HFM app</b> is what to type into the search box of "
            "the HFM app to find it. HFM may not offer every market listed here; if you cannot find one, it is "
            "simply not available there.</p><p>Prices come from free public data (Yahoo Finance) and can differ a "
            "little from HFM's prices.</p><p>Click the <b>star</b> to add a market to <b>My markets</b>, so you can "
            "choose all your markets at once on the other pages.</p>"))
        lay.addWidget(label("Type in the search box to find a market. Click the ☆ to add it to My markets. "
                            "Double-click a market to see what the strategies say about it today.", "muted"))
        row = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search, e.g. gold, bitcoin, apple, EUR...")
        self.search.setClearButtonEnabled(True)
        row.addWidget(self.search, 1)
        row.addWidget(QLabel("Show:"))
        self.kind = QComboBox()
        self.kind.addItem("All markets", "")
        self.kind.addItem("My markets ★", "mine")
        self.kind.addItem("Popular markets", "popular")
        for k, v in CLASS_NAMES.items():
            self.kind.addItem(v, k)
        row.addWidget(self.kind)
        lay.addLayout(row)
        self.table = QTableWidget(0, len(COLS))
        self.table.setHorizontalHeaderLabels(COLS)
        self.table.verticalHeader().hide()
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(QHeaderView.ResizeToContents)
        hh.setStretchLastSection(True)
        lay.addWidget(self.table, 1)
        self.prices: dict = {}
        self.search.textChanged.connect(self.apply_filter)
        self.kind.currentIndexChanged.connect(self.apply_filter)
        self.table.cellClicked.connect(self.clicked)
        self.table.cellDoubleClicked.connect(self.double_clicked)
        state.summary_changed.connect(self.load_prices)
        self.fill()
        self.job = None
        self._loaded = False

    def on_show(self, arg=None):
        if not self._loaded:
            self._loaded = True
            self.load_prices()

    def load_prices(self):
        if self.job is not None:
            return
        self.job = Job(data.latest_prices)
        self.job.done.connect(self._prices_done)
        self.job.failed.connect(lambda m: setattr(self, "job", None))
        self.job.start()

    def _prices_done(self, prices):
        self.job = None
        self.prices = prices
        self.fill()

    def fill(self):
        mine = set(self.state.prefs.my_markets)
        self.table.setRowCount(len(MARKETS))
        for r, m in enumerate(MARKETS):
            star = QTableWidgetItem("★" if m.ticker in mine else "☆")
            star.setTextAlignment(Qt.AlignCenter)
            star.setForeground(QColor("#E3A008" if m.ticker in mine else "#9AA5B1"))
            star.setToolTip("Click to add to / remove from My markets")
            star.setData(Qt.UserRole, m.ticker)
            self.table.setItem(r, 0, star)
            self.table.setItem(r, 1, QTableWidgetItem(m.name))
            self.table.setItem(r, 2, QTableWidgetItem(m.kind))
            self.table.setItem(r, 3, QTableWidgetItem(m.hfm or "-"))
            p = self.prices.get(m.ticker)
            if p:
                c, ch, d = p
                a = QTableWidgetItem(_p(c))
                a.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                b = QTableWidgetItem(f"{ch:+.2f}%" if np.isfinite(ch) else "-")
                b.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                b.setForeground(QColor(color_for(ch if np.isfinite(ch) else 0)))
                self.table.setItem(r, 4, a)
                self.table.setItem(r, 5, b)
                self.table.setItem(r, 6, QTableWidgetItem(f"{d:%d %b %Y}"))
            else:
                for c in (4, 5, 6):
                    self.table.setItem(r, c, QTableWidgetItem("-"))
        self.apply_filter()

    def apply_filter(self):
        q = self.search.text().strip().lower()
        kind = self.kind.currentData()
        mine = set(self.state.prefs.my_markets)
        for r, m in enumerate(MARKETS):
            hay = f"{m.name} {m.ticker} {m.hfm} {m.kind}".lower()
            ok = (not q or q in hay) and (
                not kind or (kind == "mine" and m.ticker in mine) or (kind == "popular" and m.popular)
                or kind == m.cls)
            self.table.setRowHidden(r, not ok)

    def clicked(self, r, c):
        if c != 0:
            return
        t = MARKETS[r].ticker
        mine = self.state.prefs.my_markets
        mine = [x for x in mine if x != t] if t in mine else mine + [t]
        self.state.prefs.set("my_markets", mine)
        self.fill()

    def double_clicked(self, r, c):
        if c != 0:
            self.state.go.emit("today", MARKETS[r].ticker)
