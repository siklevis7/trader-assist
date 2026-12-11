"""Strategies explained: what each one does, in everyday words."""
from __future__ import annotations

import html

from PySide6.QtWidgets import QHBoxLayout, QListWidget, QListWidgetItem, QTextBrowser, QVBoxLayout, QWidget

from ...daily.strategies import STRATEGIES
from ...daily.verdicts import VERDICT_TEXT, judge
from ..common import button, heading_row, label, page_widget


class StrategiesPage(QWidget):
    def __init__(self, state):
        super().__init__()
        self.state = state
        w, lay = page_widget()
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(w)
        lay.addLayout(heading_row("Strategies explained"))
        lay.addWidget(label("Click a strategy on the left to read what it does, its exact rules in everyday words, "
                            "and how it has done.", "muted"))
        row = QHBoxLayout()
        self.list = QListWidget()
        self.list.setFixedWidth(400)
        for s in STRATEGIES:
            it = QListWidgetItem(s.name)
            it.setData(256, s.key)
            self.list.addItem(it)
        row.addWidget(self.list)
        right = QVBoxLayout()
        self.text = QTextBrowser()
        self.text.setOpenExternalLinks(True)
        self.text.setStyleSheet("QTextBrowser { background: white; border: 1px solid #DFE4EA; border-radius: 8px; "
                                "padding: 10px; font-size: 11pt; }")
        right.addWidget(self.text, 1)
        btns = QHBoxLayout()
        self.b_today = button("What does it say today?")
        self.b_today.clicked.connect(lambda: self.state.go.emit("today", None))
        self.b_calc = button("Try it in the calculator")
        self.b_calc.clicked.connect(lambda: self.state.go.emit("whatif", None))
        btns.addWidget(self.b_today)
        btns.addWidget(self.b_calc)
        btns.addStretch()
        right.addLayout(btns)
        row.addLayout(right, 1)
        lay.addLayout(row, 1)
        self.list.currentRowChanged.connect(self.show_row)
        self._verdicts = None
        state.summary_changed.connect(lambda: setattr(self, "_verdicts", None))
        self.list.setCurrentRow(1)

    def on_show(self, arg=None):
        if isinstance(arg, str):
            for i, s in enumerate(STRATEGIES):
                if s.key == arg:
                    self.list.setCurrentRow(i)
                    return
        self.show_row(self.list.currentRow())

    def verdicts(self):
        if self._verdicts is None and self.state.markets:
            self._verdicts = {p: {v.key: v for v in judge(self.state.markets, p).verdicts} for p in ("recent", "all")}
        return self._verdicts or {}

    def show_row(self, i):
        if i < 0:
            return
        s = STRATEGIES[i]
        rules = "".join(f"<p>{html.escape(p)}</p>" for p in s.rules.split("\n") if p.strip())
        parts = [f"<h2>{html.escape(s.name)}</h2>",
                 f"<p style='font-size:12pt'><b>In one sentence:</b> {html.escape(s.one_line)}</p>",
                 "<h3>The exact rules</h3>", rules,
                 "<p><i>All decisions are made after the day's market close. Trades happen at the next day's opening "
                 "price. Only one trade at a time per market.</i></p>",
                 f"<h3>Where it comes from</h3><p>{html.escape(s.source)}</p>"]
        if s.can_sell:
            parts.append("<p><b>Note:</b> this strategy also SELLS (bets on prices falling). In the HFM app that is "
                         "the 'Sell' button.</p>")
        v = self.verdicts()
        if v and not s.benchmark:
            parts.append("<h3>How has it done? (all 201 markets, after costs)</h3><ul>")
            for p, title in (("recent", "Last 10 years"), ("all", "All history")):
                x = v[p].get(s.key)
                if x:
                    word, why = VERDICT_TEXT[x.status]
                    parts.append(f"<li><b>{title}: {word}.</b> {why} Average {x.avg_pct:+.2f}% per trade over "
                                 f"{x.trades:,} trades; {x.win_pct:.0f}% of trades won. It beat simply buying and "
                                 f"holding in {x.beat_hold} of {x.hold_markets} markets.</li>")
            parts.append("</ul>")
        elif s.benchmark:
            parts.append("<h3>Why it is here</h3><p>Every other strategy is compared with this one. Buying and holding "
                         "costs almost nothing in effort and fees, so a strategy has to beat it to be worth the "
                         "trouble.</p>")
        self.text.setHtml("".join(parts))
