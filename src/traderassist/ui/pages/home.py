"""Home: are the prices fresh, where to start, and how the strategies did over the last 12 months."""
from __future__ import annotations

import numpy as np
from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import (QFrame, QGridLayout, QHBoxLayout, QLabel, QProgressBar, QScrollArea, QSizePolicy,
                               QVBoxLayout, QWidget)

from ...daily.markets import POPULAR
from ...daily.strategies import BY_KEY
from ..common import (ACCENT, C, INK2, MUTED, RULE, button, card_frame, color_for, label, mono_font, money,
                      page_widget)


class NavRow(QFrame):
    """A whole row you can click: a title, one line explaining it, and 'Open'."""
    clicked = Signal()

    def __init__(self, title: str, text: str):
        super().__init__()
        self.setObjectName("navRow")
        self.setCursor(Qt.PointingHandCursor)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(16, 12, 16, 12)
        lay.setSpacing(16)
        col = QVBoxLayout()
        col.setSpacing(2)
        col.addWidget(label(title, "h3"))
        col.addWidget(label(text, "secondary"))
        lay.addLayout(col, 1)
        go = QLabel("Open  →")
        go.setStyleSheet(f"color: {ACCENT}; font-size: 13px;")
        lay.addWidget(go, 0, Qt.AlignVCenter)

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.clicked.emit()
        super().mouseReleaseEvent(e)


class DivergingBar(QWidget):
    """A thin bar from a centre line: left for a loss, right for a profit (scaled to the biggest value)."""

    def __init__(self, value: float, scale: float, highlight: bool):
        super().__init__()
        self.value, self.scale, self.highlight = value, max(scale, 1e-9), highlight
        self.setFixedHeight(20)
        self.setMinimumWidth(100)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        mid = w / 2
        p.fillRect(QRectF(mid - 0.5, 0, 1, h), QColor(RULE))
        length = (w / 2 - 4) * min(1.0, abs(self.value) / self.scale)
        x = mid if self.value >= 0 else mid - length
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(ACCENT if self.highlight else C["BAR_QUIET"]))
        p.drawRoundedRect(QRectF(x, h / 2 - 4, max(length, 1.5), 8), 2, 2)
        p.end()


class HomePage(QScrollArea):
    def __init__(self, state):
        super().__init__()
        self.state = state
        self.setWidgetResizable(True)
        w, lay = page_widget()
        lay.setSpacing(24)
        self.setWidget(w)

        head = QVBoxLayout()
        head.setSpacing(8)
        head.addWidget(label("Daily strategy instructions for 201 markets", "h1"))
        lead = label(
            "TraderAssist follows well-known trading strategies on gold, oil, currencies, Bitcoin, share indices and "
            "big company shares, using each day's closing prices. It tells you what each strategy says to do today, "
            "and how much you would have made or lost by following it exactly.", "lead")
        lead.setMaximumWidth(860)
        head.addWidget(lead)
        lay.addLayout(head)

        # --- prices
        f, cl = card_frame()
        top = QHBoxLayout()
        top.setSpacing(16)
        col = QVBoxLayout()
        col.setSpacing(4)
        col.addWidget(label("Prices", "h2"))
        self.updated = label("")
        col.addWidget(self.updated)
        top.addLayout(col, 1)
        self.btn_update = button("Update prices now", "bigButton")
        self.btn_update.setToolTip("Download the newest daily prices for all 201 markets")
        self.btn_update.clicked.connect(lambda: self.state.refresh(force=True))
        top.addWidget(self.btn_update, 0, Qt.AlignTop)
        cl.addLayout(top)
        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        self.progress.hide()
        cl.addWidget(self.progress)
        self.msg = label("", "muted")
        self.msg.hide()
        cl.addWidget(self.msg)
        explain = label("The app downloads the newest prices by itself when you open it, and again every few hours "
                        "while it stays open, so you rarely need the button. You need an internet connection. The "
                        "first download takes 2 to 4 minutes, later ones under a minute.", "muted")
        explain.setMaximumWidth(860)
        cl.addWidget(explain)
        lay.addWidget(f)

        # --- where to start
        start = QVBoxLayout()
        start.setSpacing(8)
        start.addWidget(label("Start here", "h2"))
        start.addSpacing(4)
        steps = [
            ("What to do today", "today",
             "Pick a market, for example Gold, and read what each strategy says: BUY, SELL, CLOSE, KEEP or nothing. "
             "Each slip shows the price and the stop loss to type into the HFM app."),
            ("What if I had started on...?", "whatif",
             "Choose a date and an amount. See how much you would have today if you had followed each strategy "
             "exactly from that day, trade by trade, with a chart."),
            ("Which strategies work?", "verdicts",
             "An honest scorecard: which strategies made money after costs over the last 10 years and over all "
             "history, and which may only have been lucky."),
            ("Help & glossary", "help",
             "New to trading? Every word explained (buy, sell, stop loss, spread...) and how to place a trade in "
             "the HFM app, step by step."),
        ]
        for title, key, text in steps:
            row = NavRow(title, text)
            row.clicked.connect(lambda k=key: self.state.go.emit(k, None))
            start.addWidget(row)
        lay.addLayout(start)

        # --- last 12 months
        f, cl = card_frame(gap=12)
        cl.addWidget(label("The last 12 months", "h2"))
        sub = label(f"If you had put $1,000 into each of the {len(POPULAR)} popular markets one year ago and followed "
                    "each strategy exactly, after trading costs, this is what each $1,000 would be worth today, "
                    "on average.", "muted")
        sub.setMaximumWidth(860)
        cl.addWidget(sub)
        self.year_box = QVBoxLayout()
        self.year_box.setSpacing(0)
        cl.addLayout(self.year_box)
        lay.addWidget(f)

        warn = label("Results from the past do not guarantee results in the future: a strategy that made money before "
                     "can lose money next. This app is not financial advice. Practise on a free demo account before "
                     "using real money, and only use money you can afford to lose.", "warn")
        lay.addWidget(warn)
        lay.addStretch()

        state.busy.connect(self.on_busy)
        state.idle.connect(self.on_idle)
        state.summary_changed.connect(self.refresh_view)
        self.refresh_view()
        if state.is_busy:
            self.on_busy("Updating prices...", 0, 0)

    def on_show(self):
        self.updated.setText(self.state.updated_text())

    def on_busy(self, msg, done, total):
        self.btn_update.setEnabled(False)
        self.btn_update.setText("Updating...")
        self.progress.show()
        self.progress.setMaximum(max(total, 0))
        self.progress.setValue(done)
        self.msg.setText(msg)
        self.msg.show()

    def on_idle(self, msg):
        self.btn_update.setEnabled(True)
        self.btn_update.setText("Update prices now")
        self.progress.hide()
        self.msg.setText(msg)
        self.updated.setText(self.state.updated_text())

    def refresh_view(self):
        self.updated.setText(self.state.updated_text())
        while self.year_box.count():
            it = self.year_box.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        mk = self.state.markets
        rows = []
        for key, s in BY_KEY.items():
            vals = [mk[t]["year"][key] for t in POPULAR if t in mk and key in mk[t].get("year", {})]
            if vals:
                rows.append((float(np.mean(vals)), s.name, key))
        if not rows:
            self.year_box.addWidget(label("This appears after the first price download.", "muted"))
            return
        rows.sort(reverse=True)
        scale = max(abs(v - 1000) for v, _, _ in rows)
        grid = QGridLayout()
        grid.setHorizontalSpacing(24)
        grid.setVerticalSpacing(0)
        for c, (txt, align) in enumerate((("Strategy", Qt.AlignLeft), ("Loss  |  Profit", Qt.AlignHCenter),
                                          ("$1,000 became", Qt.AlignRight), ("Change", Qt.AlignRight))):
            h = QLabel(txt)
            h.setObjectName("figLabel")
            h.setMinimumHeight(28)
            grid.addWidget(h, 0, c, align | Qt.AlignVCenter)
        for r, (v, name, key) in enumerate(rows, 1):
            yard = key == "buy_hold"
            nm = QLabel(name + ("  (the yardstick)" if yard else ""))
            nm.setMinimumHeight(36)
            if yard:
                nm.setStyleSheet(f"color: {ACCENT};")
            grid.addWidget(nm, r, 0)
            grid.addWidget(DivergingBar(v - 1000, scale, yard), r, 1)
            amt = QLabel(money(v))
            amt.setFont(mono_font(14))
            grid.addWidget(amt, r, 2, Qt.AlignRight | Qt.AlignVCenter)
            ch = QLabel(f"{(v / 1000 - 1) * 100:+.1f}%")
            ch.setFont(mono_font(14))
            ch.setStyleSheet(f"color: {color_for(v - 1000)};")
            grid.addWidget(ch, r, 3, Qt.AlignRight | Qt.AlignVCenter)
        grid.setColumnStretch(1, 1)
        w = QWidget()
        w.setLayout(grid)
        self.year_box.addWidget(w)
        best, worst = rows[0], rows[-1]
        foot = label(f"Best: {best[1]}. Worst: {worst[1]}. One year is a short time; the scorecard on "
                     "<a href='#verdicts' style='color:%s'>Which strategies work?</a> shows the long-term "
                     "picture." % ACCENT, "muted")
        foot.setOpenExternalLinks(False)
        foot.linkActivated.connect(lambda _: self.state.go.emit("verdicts", None))
        self.year_box.addSpacing(12)
        self.year_box.addWidget(foot)
