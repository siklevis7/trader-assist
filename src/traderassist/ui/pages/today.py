"""What to do today: one instruction card per strategy (and market)."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFrame, QHBoxLayout, QLabel, QProgressBar, QScrollArea,
                               QVBoxLayout, QWidget)

from ...daily import engine
from ...daily.instructions import Card, make_card
from ...daily.strategies import STRATEGIES, _d
from ..common import (TONE_COLORS, Job, MarketPicker, button, explain, heading_row, help_button, label,
                      page_widget)

ACTIONS_HELP = """
<p>Each card is one strategy's instruction for one market, worked out from the latest <b>completed</b> day of
prices. Do what it says when the market <b>next opens</b>, then check the app again the next day.</p>
<ul>
<li><b style='color:#1B7F3B'>BUY</b> - open a trade that makes money if the price goes <b>up</b>.</li>
<li><b style='color:#B3261E'>SELL</b> - open a trade that makes money if the price goes <b>down</b>
(called "selling short"; in the HFM app you simply press <i>Sell</i>).</li>
<li><b style='color:#9A6700'>CLOSE</b> - end the trade you have open for this strategy. Your profit or loss
becomes final.</li>
<li><b style='color:#1F6FEB'>KEEP holding</b> - you should already have this trade open. Do nothing.</li>
<li><b>Nothing to do</b> - no trade is open and none should be opened today.</li>
</ul>
<p><b>Stop loss:</b> a price you set when you open a trade. If the market reaches it, the trade closes by itself,
so a loss cannot grow without limit. Always type the stop loss shown into the HFM app.</p>
<p><b>Why "about" the price?</b> The trade is made at the next opening price, which is usually close to the last
closing price but can jump a little overnight. That is normal.</p>
<p><b>Following several strategies?</b> Each strategy is separate. If two strategies both say BUY Gold, following
both means two trades. Most people pick one strategy and stick with it.</p>
"""


class InstructionCard(QFrame):
    def __init__(self, c: Card, state, show_market: bool):
        super().__init__()
        color = TONE_COLORS.get(c.tone, "#5D6B7A")
        self.setObjectName("card")
        self.setStyleSheet(f"#card {{ border-left: 6px solid {color}; }}")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 12, 16, 12)
        top = QHBoxLayout()
        top.addWidget(label(f"<span style='font-size:14pt; font-weight:bold; color:{color}'>{c.title}</span>"), 1)
        top.addWidget(help_button("What does this card mean?", ACTIONS_HELP))
        lay.addLayout(top)
        sub = f"Strategy: <b>{c.strategy}</b>"
        if show_market:
            sub = f"Market: <b>{c.market}</b>" + (f" (HFM: {c.hfm})" if c.hfm else "") + " &nbsp;|&nbsp; " + sub
        lay.addWidget(label(sub, "muted"))
        if c.action != "WAIT":
            for i, s in enumerate(c.steps, 1):
                lay.addWidget(label(f"<b>{i}.</b> {s}"))
        if c.note:
            lay.addWidget(label(c.note, "muted"))
        if c.when and c.action != "WAIT":
            lay.addWidget(label(f"<i>{c.when}</i>", "muted"))
        row = QHBoxLayout()
        b = button("About this strategy")
        b.clicked.connect(lambda: state.go.emit("strategies", c.strategy_key))
        row.addWidget(b)
        b2 = button("How has it done? (calculator)")
        b2.clicked.connect(lambda: state.go.emit("whatif", {"ticker": c.ticker}))
        row.addWidget(b2)
        row.addStretch()
        lay.addLayout(row)


class TodayPage(QScrollArea):
    def __init__(self, state):
        super().__init__()
        self.state = state
        self.setWidgetResizable(True)
        w, lay = page_widget()
        self.setWidget(w)
        lay.addLayout(heading_row("What to do today", "What does this page show?", ACTIONS_HELP))
        lay.addWidget(label("Choose a market (you can type to search, e.g. 'gold' or 'bitcoin') to see what every "
                            "strategy says to do with it now. Or choose <b>All popular markets</b> to see every "
                            "market at once for one strategy.", "muted"))
        row = QHBoxLayout()
        row.addWidget(QLabel("Market:"))
        self.picker = MarketPicker(state.prefs)
        row.addWidget(self.picker)
        row.addSpacing(16)
        row.addWidget(QLabel("Strategy:"))
        self.strat = QComboBox()
        self.strat.addItem("All strategies", "")
        for s in STRATEGIES:
            if not s.benchmark:
                self.strat.addItem(s.name, s.key)
        row.addWidget(self.strat)
        row.addStretch()
        lay.addLayout(row)
        self.only_action = QCheckBox("Only show cards where something needs doing (buy, sell or close)")
        lay.addWidget(self.only_action)
        self.info = label("", "note")
        lay.addWidget(self.info)
        self.progress = QProgressBar()
        self.progress.setMaximum(0)
        self.progress.hide()
        lay.addWidget(self.progress)
        self.cards_box = QVBoxLayout()
        self.cards_box.setSpacing(10)
        lay.addLayout(self.cards_box)
        lay.addStretch()
        self.job = None
        self.picker.currentIndexChanged.connect(self.reload)
        self.strat.currentIndexChanged.connect(self.reload)
        self.only_action.toggled.connect(self.reload)
        state.summary_changed.connect(self.reload)
        self._shown = False

    def on_show(self, arg=None):
        if isinstance(arg, str):
            i = self.picker.findData(arg)
            if i >= 0:
                self.picker.setCurrentIndex(i)
        self.picker.reload()
        if not self._shown:
            self._shown = True
            self.reload()

    def _clear(self):
        while self.cards_box.count():
            it = self.cards_box.takeAt(0)
            if it.widget():
                it.widget().deleteLater()

    def reload(self):
        self._clear()
        tickers = self.picker.tickers()
        if not tickers:
            self.info.setText("You have not starred any markets yet. Go to <b>Markets</b> and click the star next "
                              "to the markets you care about.")
            return
        if self.picker.is_group():
            self.show_cards(self.group_cards(tickers), True)
            return
        self.progress.show()
        self.job = Job(engine.get_market, tickers[0])
        self.job.done.connect(self._single_done)
        self.job.failed.connect(lambda m: self._message("Could not work this out: " + m.split("\n")[0]))
        self.job.start()

    def _message(self, text):
        self.progress.hide()
        self.info.setText(text)

    def _single_done(self, got):
        self.progress.hide()
        if got is None:
            self._message("There are no saved prices for this market yet. Go to <b>Home</b> and press "
                          "<b>Update prices now</b>.")
            return
        res = got[0]
        key = self.strat.currentData()
        cards = [make_card(r) for k, r in res.items() if not r.strategy.benchmark and (not key or k == key)]
        self.show_cards(cards, False)

    def group_cards(self, tickers) -> list[Card]:
        mk = self.state.markets
        key = self.strat.currentData()
        cards = []
        for t in tickers:
            for k, c in mk.get(t, {}).get("cards", {}).items():
                if k != "buy_hold" and (not key or k == key):
                    cards.append(c)
        if not mk:
            self.info.setText("Prices are still being downloaded. This page fills in as soon as that is finished.")
        return cards

    def show_cards(self, cards: list[Card], group: bool):
        order = {"NEW": 0, "REVERSE": 0, "CLOSE": 1, "HOLD": 2, "WAIT": 3}
        total = len(cards)
        if self.only_action.isChecked():
            cards = [c for c in cards if c.actionable]
        cards.sort(key=lambda c: order.get(c.action, 9))
        n_do = sum(c.actionable for c in cards)
        n_hold = sum(c.action == "HOLD" for c in cards)
        when = next((c.when for c in cards if c.when), "")
        txt = (f"<b>{n_do}</b> card(s) need you to do something, <b>{n_hold}</b> say keep holding"
               f"{'' if self.only_action.isChecked() else f', the rest say nothing to do'} "
               f"({total} cards in all). {when}")
        self.info.setText(txt)
        for c in cards[:400]:
            self.cards_box.addWidget(InstructionCard(c, self.state, group))
        if len(cards) > 400:
            self.cards_box.addWidget(label(f"... and {len(cards) - 400} more. Choose one strategy to see fewer cards.",
                                           "muted"))
        if not cards:
            self.cards_box.addWidget(label("Nothing needs doing today for this choice.", "muted"))
