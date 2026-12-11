"""Which strategies work? An honest scorecard over three periods."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QAbstractItemView, QButtonGroup, QCheckBox, QHBoxLayout, QHeaderView,
                               QScrollArea, QTableWidget, QTableWidgetItem)

from ...daily.verdicts import PERIODS, VERDICT_TEXT, judge
from ..common import AMBER, GREEN, GREY, RED, button, heading_row, label, page_widget

STATUS_COLOR = {"holding_up": GREEN, "promising": AMBER, "not_proven": GREY, "losing": RED, "too_few": GREY}

HELP = """
<p>Every strategy is followed on all 201 markets, trade by trade, with trading costs taken off. Then its results
are added up to answer one question: <b>has it made money on average, and by enough that it is unlikely to be
luck?</b></p>
<ul>
<li><b style='color:#1B7F3B'>Has made money</b> - a clear average profit. Even then, the future may differ.</li>
<li><b style='color:#9A6700'>Maybe</b> - an average profit, but small enough that it could be luck.</li>
<li><b>Can't tell</b> - close to zero; no better than flipping a coin.</li>
<li><b style='color:#B3261E'>Has lost money</b> - lost money on average after costs.</li>
<li><b>Not enough trades yet</b> - too few trades to judge.</li>
</ul>
<p><b>The three periods:</b> <i>Since tracking began</i> only counts trades from 28 November 2026 onwards - prices
nobody could have seen when the strategies were chosen, so it is the fairest test, but it needs months to fill up.
<i>Last 10 years</i> shows how the strategies did in today's markets. <i>All history</i> uses every price available
(back to 1928 for some markets).</p>
<p><b>Why "unlikely to be luck" matters:</b> if you test enough strategies on enough markets, some will look
great purely by chance - like a few people in a big crowd guessing ten coin flips in a row. The app counts that and
tells you how many good-looking results luck alone would produce.</p>
<p><b>Why can the average be positive when it lost money in most markets?</b> The average per trade is pulled up
by a few very big winning trades (often in Bitcoin and other fast-moving markets). Meanwhile a long run of small losses
shrinks your money more than the average suggests. "Made money in ... markets" is the plainer measure: it counts the
markets where following the strategy ended with more money than it started with.</p>
<p><b>Score (more detail):</b> a statistical measure of how sure we can be the average is not zero. Each week
counts once, because markets often move together. Above 2 is fairly convincing; below 1 means it could easily be
luck.</p>
"""


def _it(text, color=None, left=False):
    it = QTableWidgetItem(text)
    it.setTextAlignment((Qt.AlignLeft if left else Qt.AlignRight) | Qt.AlignVCenter)
    if color:
        it.setForeground(QColor(color))
    return it


class VerdictsPage(QScrollArea):
    COLS = ["Strategy", "Verdict", "Average per trade", "Trades", "Trades won", "Made money in",
            "Beat buy & hold in", "Score"]

    def __init__(self, state):
        super().__init__()
        self.state = state
        self.setWidgetResizable(True)
        w, lay = page_widget()
        self.setWidget(w)
        lay.addLayout(heading_row("Which strategies work?", "How to read this page", HELP))
        lay.addWidget(label("Each strategy was followed on every market, after trading costs. Choose a period:",
                            "muted"))
        row = QHBoxLayout()
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self.period = "recent"
        for key in ("recent", "all", "forward"):
            b = button(PERIODS[key][0])
            b.setCheckable(True)
            b.setChecked(key == self.period)
            b.setStyleSheet("QPushButton:checked { background: #1F6FEB; color: white; border-color: #1F6FEB; }")
            b.clicked.connect(lambda _=False, k=key: self.set_period(k))
            self.group.addButton(b)
            row.addWidget(b)
        row.addStretch()
        self.more = QCheckBox("Show more detail")
        self.more.toggled.connect(self.refresh_view)
        row.addWidget(self.more)
        lay.addLayout(row)
        self.period_note = label("", "note")
        lay.addWidget(self.period_note)
        self.table = QTableWidget(0, len(self.COLS))
        self.table.setHorizontalHeaderLabels(self.COLS)
        self.table.verticalHeader().hide()
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setMinimumHeight(380)
        self.table.cellDoubleClicked.connect(self._open_strategy)
        lay.addWidget(self.table)
        lay.addWidget(label("Double-click a strategy to read how it works.", "muted"))
        self.luck = label("", "note")
        lay.addWidget(self.luck)
        lay.addWidget(label(
            "<b>The honest summary:</b> no strategy here is a money machine. Most did not beat simply buying and "
            "holding a market. The ones marked 'Has made money' earned a small average profit per trade over many "
            "years, with long losing stretches along the way. If you want to try one, try it on a free demo account "
            "first.", "warn"))
        lay.addStretch()
        state.summary_changed.connect(self.refresh_view)
        self.keys: list[str] = []

    def on_show(self, arg=None):
        if not self.table.rowCount():
            self.refresh_view()

    def set_period(self, key):
        self.period = key
        self.refresh_view()

    def _open_strategy(self, r, c):
        if 0 <= r < len(self.keys):
            self.state.go.emit("strategies", self.keys[r])

    def refresh_view(self):
        mk = self.state.markets
        notes = {
            "recent": "Trades from the last 10 years: how the strategies did in today's markets.",
            "all": "Every trade over all the price history available (back to 1928 for some markets).",
            "forward": ("Only trades from 28 November 2026, when tracking began. These prices did not exist when the "
                        "strategies were chosen, so this is the fairest test - but it needs a few months of trades "
                        "before anything can be judged."),
        }
        self.period_note.setText(notes[self.period])
        self.table.setColumnHidden(7, not self.more.isChecked())
        if not mk:
            self.table.setRowCount(0)
            self.luck.setText("The scorecard appears after the first price download (see Home).")
            return
        rep = judge(mk, self.period)
        self.keys = [v.key for v in rep.verdicts]
        self.table.setRowCount(len(rep.verdicts))
        for r, v in enumerate(rep.verdicts):
            word, why = VERDICT_TEXT[v.status]
            vit = _it(word, STATUS_COLOR[v.status], left=True)
            vit.setToolTip(why)
            f = vit.font()
            f.setBold(True)
            vit.setFont(f)
            cells = [
                _it(v.name, left=True), vit,
                _it(f"{v.avg_pct:+.2f}%" if v.trades else "-", GREEN if v.avg_pct > 0 else RED if v.avg_pct < 0 else None),
                _it(f"{v.trades:,}"),
                _it(f"{v.win_pct:.0f}%" if v.trades else "-"),
                _it(f"{v.markets_up} of {v.markets} markets" if v.markets else "-"),
                _it(f"{v.beat_hold} of {v.hold_markets} markets" if v.hold_markets else "-"),
                _it(f"{v.t:.2f}"),
            ]
            for c, it in enumerate(cells):
                self.table.setItem(r, c, it)
        self.table.setToolTip("Average per trade: the average profit or loss of one trade, as a % of the money in it, "
                              "after costs.\nMade money in: markets where following it ended with more money than "
                              "it started.\nBeat buy & hold in: markets where it ended with more than simply buying "
                              "and keeping.")
        if rep.combos_judged:
            self.luck.setText(
                f"<b>Luck check:</b> {rep.combos_judged:,} strategy-and-market pairs had enough trades to judge on "
                f"their own. <b>{rep.combos_good}</b> of them look clearly profitable. Pure luck would make about "
                f"<b>{rep.luck_expected:.0f}</b> look that good even if no strategy worked. "
                + ("So most of the good-looking pairs could be luck - be careful picking a 'winner' from one market."
                   if rep.combos_good <= rep.luck_expected * 2 else
                   "That is clearly more than luck alone would explain, but any single pair may still be luck."))
        else:
            self.luck.setText("<b>Luck check:</b> not enough trades yet in this period.")
