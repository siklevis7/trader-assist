"""Which strategies work? An honest scorecard over three periods."""
from __future__ import annotations

from PySide6.QtWidgets import QButtonGroup, QCheckBox, QHBoxLayout, QScrollArea

from ...daily.verdicts import PERIODS, VERDICT_TEXT
from ..common import (AMBER, GREEN, GREY, RED, button, cell, fast_table, fill_table, heading_row, label,
                      page_widget)

STATUS_COLOR = {"holding_up": GREEN, "promising": AMBER, "not_proven": GREY, "losing": RED, "too_few": GREY}

HELP = """
<p>Every strategy is followed on all 201 markets, trade by trade, with trading costs taken off. Then its results
are added up to answer one question: <b>has it made money on average, and by enough that it is unlikely to be
luck?</b></p>
<ul>
<li><span class='good'>Has made money</span> - a clear average profit. Even then, the future may differ.</li>
<li><span class='maybe'>Maybe</span> - an average profit, but small enough that it could be luck.</li>
<li><b>Can't tell</b> - close to zero; no better than flipping a coin.</li>
<li><span class='bad'>Has lost money</span> - lost money on average after costs.</li>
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


class VerdictsPage(QScrollArea):
    COLS = ["Strategy", "Verdict", "Average per trade", "Trades", "Trades won", "Made money in",
            "Beat buy and hold in", "Score"]

    def __init__(self, state):
        super().__init__()
        self.state = state
        self.setWidgetResizable(True)
        w, lay = page_widget()
        lay.setSpacing(16)
        self.setWidget(w)
        lay.addLayout(heading_row("Which strategies work?", "How to read this page", HELP))
        intro = label("Each strategy was followed on every market, trade by trade, after trading costs. Choose "
                      "which years to look at:", "lead")
        intro.setMaximumWidth(860)
        lay.addWidget(intro)
        row = QHBoxLayout()
        row.setSpacing(0)
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self.period = "recent"
        for key in ("recent", "all", "forward"):
            b = button(PERIODS[key][0], "segment")
            b.setCheckable(True)
            b.setChecked(key == self.period)
            b.clicked.connect(lambda _=False, k=key: self.set_period(k))
            self.group.addButton(b)
            row.addWidget(b)
        row.addStretch()
        self.more = QCheckBox("Show the statistical score")
        self.more.toggled.connect(self.refresh_view)
        row.addWidget(self.more)
        lay.addLayout(row)
        self.period_note = label("", "muted")
        lay.addWidget(self.period_note)
        self.table = fast_table(self.COLS, numeric={2, 3, 4, 5, 6, 7})
        self.table.setMinimumHeight(11 * 34 + 44)
        self.table.cellDoubleClicked.connect(self._open_strategy)
        lay.addWidget(self.table)
        lay.addWidget(label("Double-click a strategy to read how it works. Hover over a verdict for what it means.",
                            "muted"))
        self.luck = label("", "note")
        lay.addWidget(self.luck)
        lay.addWidget(label(
            "<b>The honest summary:</b> no strategy here is a money machine. Most did not beat simply buying and "
            "holding a market. The ones marked Has made money earned a small average profit per trade over many "
            "years, with long losing stretches along the way. If you want to try one, try it on a free demo account "
            "first.", "warn"))
        lay.addStretch()
        state.summary_changed.connect(self.refresh_view)
        self.keys: list[str] = []
        self.refresh_view()

    def on_show(self, arg=None):
        pass

    def set_period(self, key):
        self.period = key
        self.refresh_view()

    def _open_strategy(self, r, c):
        if 0 <= r < len(self.keys):
            self.state.go.emit("strategies", self.keys[r])

    def refresh_view(self):
        notes = {
            "recent": "Trades from the last 10 years: how the strategies did in today's markets.",
            "all": "Every trade over all the price history available (back to 1928 for some markets).",
            "forward": ("Only trades from 28 November 2026, when tracking began. These prices did not exist when the "
                        "strategies were chosen, so this is the fairest test, but it needs a few months of trades "
                        "before anything can be judged."),
        }
        self.period_note.setText(notes[self.period])
        self.table.setColumnHidden(7, not self.more.isChecked())
        rep = self.state.reports.get(self.period)
        if rep is None:
            self.table.setRowCount(0)
            self.luck.setText("The scorecard appears after the first price download (see Home).")
            return
        self.keys = [v.key for v in rep.verdicts]
        rows = []
        for v in rep.verdicts:
            word, why = VERDICT_TEXT[v.status]
            vit = cell(f"\u25CF  {word}", STATUS_COLOR[v.status])
            vit.setToolTip(why)
            rows.append([
                cell(v.name), vit,
                cell(f"{v.avg_pct:+.2f}%" if v.trades else "-",
                     GREEN if v.avg_pct > 0 else RED if v.avg_pct < 0 else None, numeric=True),
                cell(f"{v.trades:,}", numeric=True),
                cell(f"{v.win_pct:.0f}%" if v.trades else "-", numeric=True),
                cell(f"{v.markets_up} of {v.markets}" if v.markets else "-", numeric=True),
                cell(f"{v.beat_hold} of {v.hold_markets}" if v.hold_markets else "-", numeric=True),
                cell(f"{v.t:.2f}", numeric=True),
            ])
        fill_table(self.table, rows)
        self.table.setToolTip("Average per trade: the average profit or loss of one trade, as a % of the money in it, "
                              "after costs.\nMade money in: markets where following it ended with more money than "
                              "it started.\nBeat buy and hold in: markets where it ended with more than simply "
                              "buying and keeping.")
        if rep.combos_judged:
            self.luck.setText(
                f"<b>Luck check:</b> {rep.combos_judged:,} strategy-and-market pairs had enough trades to judge on "
                f"their own. {rep.combos_good} of them look clearly profitable. Pure luck would make about "
                f"{rep.luck_expected:.0f} look that good even if no strategy worked. "
                + ("So most of the good-looking pairs could be luck: be careful picking a winner from one market."
                   if rep.combos_good <= rep.luck_expected * 2 else
                   "That is clearly more than luck alone would explain, but any single pair may still be luck."))
        else:
            self.luck.setText("<b>Luck check:</b> not enough trades yet in this period.")
