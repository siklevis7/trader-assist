"""Markets: every market the app follows, its latest price, and a star to add it to 'My markets'."""
from __future__ import annotations

import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QComboBox, QHBoxLayout, QLabel, QLineEdit, QVBoxLayout, QWidget

from ...daily.markets import CLASS_NAMES, MARKETS
from ...daily.strategies import _p
from ..common import (ACCENT, MUTED, cell, color_for, fast_table, fill_table, heading_row, label, page_widget)

COLS = ["★", "Market", "Type", "Name in the HFM app", "Latest price", "Change on the day", "Price date"]

HELP = ("<p>A <b>market</b> is anything you can trade: gold, oil, a currency pair such as EUR/USD (euro against "
        "US dollar), a stock index such as the S&amp;P 500 (the 500 biggest US companies), Bitcoin, or one company's "
        "shares such as Apple.</p><p><b>Name in the HFM app</b> is what to type into the search box of the HFM app "
        "to find it. HFM may not offer every market listed here; if you cannot find one, it is simply not "
        "available there.</p><p>Prices come from free public data (Yahoo Finance) and can differ a little from "
        "HFM's prices.</p><p>Click the <b>star</b> to add a market to <b>My markets</b>, so you can choose all your "
        "markets at once on the other pages.</p>")


class MarketsPage(QWidget):
    def __init__(self, state):
        super().__init__()
        self.state = state
        w, lay = page_widget()
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(w)
        lay.addLayout(heading_row("Markets", "About markets", HELP))
        lay.addWidget(label("Search for a market. Click the star to add it to My markets. Double-click a market to "
                            "see what the strategies say about it today.", "lead"))
        row = QHBoxLayout()
        row.setSpacing(12)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search")
        self.search.setToolTip("For example gold, bitcoin, apple or EUR")
        self.search.setClearButtonEnabled(True)
        row.addWidget(self.search, 1)
        row.addSpacing(8)
        row.addWidget(QLabel("Show"))
        self.kind = QComboBox()
        self.kind.addItem("All markets", "")
        self.kind.addItem("My markets", "mine")
        self.kind.addItem("Popular markets", "popular")
        for k, v in CLASS_NAMES.items():
            self.kind.addItem(v, k)
        self.kind.setMinimumWidth(220)
        row.addWidget(self.kind)
        lay.addLayout(row)
        self.count = label("", "muted")
        lay.addWidget(self.count)
        self.table = fast_table(COLS, numeric={4, 5, 6})
        lay.addWidget(self.table, 1)
        self.search.textChanged.connect(self.apply_filter)
        self.kind.currentIndexChanged.connect(self.apply_filter)
        self.table.cellClicked.connect(self.clicked)
        self.table.cellDoubleClicked.connect(self.double_clicked)
        self.table.itemActivated.connect(lambda it: self.double_clicked(it.row(), it.column()))
        state.summary_changed.connect(self.fill)
        self.fill()

    def on_show(self, arg=None):
        self.search.setFocus()

    def _star(self, on: bool):
        it = cell("★" if on else "☆", ACCENT if on else MUTED)
        it.setTextAlignment(Qt.AlignCenter)
        it.setToolTip("Click to add to / remove from My markets")
        return it

    def fill(self):
        """Prices come from the saved summary, so this is instant (no files are read here)."""
        mine = set(self.state.prefs.my_markets)
        mk = self.state.markets
        rows = []
        for m in MARKETS:
            p = mk.get(m.ticker, {}).get("price")
            if p:
                c, ch, d = p
                ok = np.isfinite(ch)
                figs = [cell(_p(c), numeric=True),
                        cell(f"{ch:+.2f}%" if ok else "-", color_for(ch if ok else 0), numeric=True),
                        cell(f"{d:%d %b %Y}", numeric=True)]
            else:
                figs = [cell("-", numeric=True) for _ in range(3)]
            rows.append([self._star(m.ticker in mine), cell(m.name), cell(m.kind, MUTED), cell(m.hfm or "-")] + figs)
        fill_table(self.table, rows)
        self.table.setColumnWidth(0, 44)
        self.apply_filter()

    def apply_filter(self):
        q = self.search.text().strip().lower()
        kind = self.kind.currentData()
        mine = set(self.state.prefs.my_markets)
        shown = 0
        self.table.setUpdatesEnabled(False)
        for r, m in enumerate(MARKETS):
            hay = f"{m.name} {m.ticker} {m.hfm} {m.kind}".lower()
            ok = (not q or q in hay) and (
                not kind or (kind == "mine" and m.ticker in mine) or (kind == "popular" and m.popular)
                or kind == m.cls)
            self.table.setRowHidden(r, not ok)
            shown += ok
        self.table.setUpdatesEnabled(True)
        self.count.setText(f"{shown} of {len(MARKETS)} markets")

    def clicked(self, r, c):
        if c != 0:
            return
        t = MARKETS[r].ticker
        mine = self.state.prefs.my_markets
        on = t not in mine
        mine = mine + [t] if on else [x for x in mine if x != t]
        self.state.prefs.set("my_markets", mine)
        self.table.setItem(r, 0, self._star(on))          # change just this star, not the whole table
        if self.kind.currentData() == "mine":
            self.apply_filter()

    def double_clicked(self, r, c):
        if c != 0:
            self.state.go.emit("today", MARKETS[r].ticker)
