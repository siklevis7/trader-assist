"""Home: are the prices fresh, how to use the app, and how the strategies did over the last 12 months."""
from __future__ import annotations

import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QGridLayout, QHBoxLayout, QLabel, QProgressBar, QScrollArea, QVBoxLayout,
                               QWidget)

from ...daily.markets import POPULAR
from ...daily.strategies import BY_KEY
from ..common import (GREEN, RED, button, card_frame, color_for, label, money, page_widget)


class HomePage(QScrollArea):
    def __init__(self, state):
        super().__init__()
        self.state = state
        self.setWidgetResizable(True)
        w, lay = page_widget()
        self.setWidget(w)

        lay.addWidget(label("Welcome to TraderAssist", "h1"))
        lay.addWidget(label(
            "This app follows well-known trading strategies on 201 markets (gold, oil, currencies, Bitcoin, share "
            "indices and big company shares) using each day's closing prices. It tells you what each strategy says "
            "to do today, and shows how much money you would have made or lost if you had followed it exactly.",
            "muted"))

        # --- prices card
        f, cl = card_frame()
        cl.addWidget(label("1. Prices", "h2"))
        self.updated = label("")
        cl.addWidget(self.updated)
        cl.addWidget(label("The app downloads the newest daily prices by itself when you open it and every few hours "
                           "while it stays open. You can also press the button. You need an internet connection; "
                           "the first download takes about 2-4 minutes, later ones under a minute.", "muted"))
        row = QHBoxLayout()
        self.btn_update = button("Update prices now", "bigButton")
        self.btn_update.clicked.connect(lambda: self.state.refresh(force=True))
        row.addWidget(self.btn_update)
        row.addStretch()
        cl.addLayout(row)
        self.progress = QProgressBar()
        self.progress.hide()
        cl.addWidget(self.progress)
        self.msg = label("", "muted")
        cl.addWidget(self.msg)
        lay.addWidget(f)

        # --- how to use
        f, cl = card_frame()
        cl.addWidget(label("2. How to use this app", "h2"))
        steps = [
            ("What to do today", "today",
             "Pick a market (for example Gold) and read what each strategy says to do: BUY, SELL, CLOSE, KEEP or "
             "nothing. Each card tells you the price and the stop loss to type into the HFM app."),
            ("What if I had started on...?", "whatif",
             "Choose a date and an amount of money. The app shows how much you would have today if you had "
             "followed each strategy exactly from that date - trade by trade, with a chart."),
            ("Which strategies work?", "verdicts",
             "An honest scorecard: which strategies have made money after costs, over the last 10 years and over "
             "all history, and which ones may only have been lucky."),
        ]
        grid = QGridLayout()
        for r, (title, key, text) in enumerate(steps):
            b = button(title, "plainButton")
            b.setMinimumWidth(240)
            b.clicked.connect(lambda _=False, k=key: self.state.go.emit(k, None))
            grid.addWidget(b, r, 0, Qt.AlignTop)
            grid.addWidget(label(text), r, 1)
        grid.setColumnStretch(1, 1)
        cl.addLayout(grid)
        cl.addWidget(label("New to trading? Read <b>Help &amp; glossary</b> in the menu on the left first: it explains "
                           "every word (buy, sell, stop loss, spread...) and how to place a trade in the HFM app.",
                           "note"))
        lay.addWidget(f)

        # --- last 12 months
        f, cl = card_frame()
        cl.addWidget(label("3. Last 12 months at a glance", "h2"))
        cl.addWidget(label(f"If you had put $1,000 into each of the {len(POPULAR)} popular markets one year ago and "
                           "followed each strategy exactly (after trading costs), this is what you would have on "
                           "average per $1,000 today:", "muted"))
        self.year_box = QVBoxLayout()
        cl.addLayout(self.year_box)
        lay.addWidget(f)

        lay.addWidget(label("<b>Important:</b> results from the past do not guarantee results in the future. A strategy "
                            "that made money before can lose money next. This app is not financial advice. Practise "
                            "on a free <b>demo account</b> before using real money, and only use money you can "
                            "afford to lose.", "warn"))
        lay.addStretch()

        state.busy.connect(self.on_busy)
        state.idle.connect(self.on_idle)
        state.summary_changed.connect(self.refresh_view)
        self.refresh_view()

    def on_show(self):
        self.updated.setText(self.state.updated_text())

    def on_busy(self, msg, done, total):
        self.btn_update.setEnabled(False)
        self.progress.show()
        self.progress.setMaximum(max(total, 0))
        self.progress.setValue(done)
        self.msg.setText(msg)

    def on_idle(self, msg):
        self.btn_update.setEnabled(True)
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
        grid = QGridLayout()
        grid.addWidget(label("<b>Strategy</b>"), 0, 0)
        grid.addWidget(label("<b>$1,000 became</b>"), 0, 1)
        grid.addWidget(label("<b>Profit / loss</b>"), 0, 2)
        for r, (v, name, key) in enumerate(rows, 1):
            nm = name + ("  (the yardstick)" if key == "buy_hold" else "")
            grid.addWidget(label(f"<b>{nm}</b>" if key == "buy_hold" else nm), r, 0)
            grid.addWidget(label(money(v)), r, 1)
            grid.addWidget(label(f"<span style='color:{color_for(v - 1000)}'>{money(v - 1000, True)} "
                                 f"({(v / 1000 - 1) * 100:+.1f}%)</span>"), r, 2)
        grid.setColumnStretch(3, 1)
        w = QWidget()
        w.setLayout(grid)
        self.year_box.addWidget(w)
        best = rows[0]
        self.year_box.addWidget(label(
            f"Best over the last 12 months: <b style='color:{GREEN}'>{best[1]}</b>. Worst: "
            f"<b style='color:{RED}'>{rows[-1][1]}</b>. One year is a short time - see <b>Which strategies work?</b> "
            "for the long-term picture.", "muted"))
