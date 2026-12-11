"""What to do today: one order slip per strategy (and market), grouped by what you need to do."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QButtonGroup, QComboBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QProgressBar,
                               QScrollArea, QVBoxLayout, QWidget)

from ...daily import engine
from ...daily.instructions import Card
from ...daily.markets import BY_TICKER
from ...daily.strategies import STRATEGIES
from ..common import (GREEN, INK, INK2, MUTED, RAISED, RED, RULE2, MarketPicker, button, card_frame, heading_row,
                      help_button, label, mono_font, page_widget, rule)
from ..procpool import ProcJob

ACTIONS_HELP = """
<p>Each slip is one strategy's instruction for one market, worked out from the latest <b>completed</b> day of
prices. Do what it says when the market <b>next opens</b>, then check the app again the next day.</p>
<ul>
<li><span class='buy'>BUY</span>: open a trade that makes money if the price goes <b>up</b>.</li>
<li><span class='sell'>SELL</span>: open a trade that makes money if the price goes <b>down</b>
(called "selling short"; in the HFM app you simply press Sell).</li>
<li><span class='close'>CLOSE</span>: end the trade you have open for this strategy. Your profit or loss
becomes final.</li>
<li><span class='keep'>KEEP</span>: you should already have this trade open. Do nothing.</li>
<li><b>NOTHING TO DO</b>: no trade is open and none should be opened today.</li>
</ul>
<p><b>Stop loss:</b> a price you set when you open a trade. If the market reaches it, the trade closes by itself,
so a loss cannot grow without limit. Always type the stop loss shown into the HFM app.</p>
<p><b>Why "about" the price?</b> The trade is made at the next opening price, which is usually close to the last
closing price but can jump a little overnight. That is normal.</p>
<p><b>Following several strategies?</b> Each strategy is separate. If two strategies both say BUY Gold, following
both means two trades. Most people pick one strategy and stick with it.</p>
"""

STAMP_STYLE = {
    "CLOSE + BUY": (GREEN, "white", GREEN),
    "CLOSE + SELL": (RED, "white", RED),
    "BUY": (GREEN, "white", GREEN),
    "SELL": (RED, "white", RED),
    "CLOSE": (INK, "white", INK),
    "KEEP": (RAISED, INK, RULE2),
    "NOTHING TO DO": ("transparent", MUTED, RULE2),
}
PAGE_SIZE = 30


def stamp(text: str) -> QLabel:
    bg, fg, border = STAMP_STYLE.get(text, STAMP_STYLE["NOTHING TO DO"])
    lb = QLabel(text)
    lb.setFont(mono_font(12, 500))
    lb.setStyleSheet(f"background: {bg}; color: {fg}; border: 1px solid {border}; border-radius: 4px; "
                     f"padding: 2px 8px;")
    return lb


class OrderSlip(QFrame):
    """One instruction, laid out like an order slip: the action, the market, and the numbers to type in."""

    def __init__(self, c: Card, state, show_market: bool):
        super().__init__()
        self.setObjectName("card")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 16, 20, 16)
        lay.setSpacing(8)

        top = QHBoxLayout()
        top.setSpacing(12)
        top.addWidget(stamp(c.stamp or c.action), 0, Qt.AlignVCenter)
        name = QLabel(c.market if show_market else c.strategy)
        name.setObjectName("h3")
        top.addWidget(name, 0, Qt.AlignVCenter)
        other = QLabel(c.strategy if show_market else "")
        other.setObjectName("muted")
        top.addWidget(other, 1, Qt.AlignVCenter)
        top.addWidget(help_button("How to read this slip", ACTIONS_HELP), 0, Qt.AlignVCenter)
        lay.addLayout(top)
        lay.addWidget(label(c.headline or c.title))

        if c.figures:
            grid = QGridLayout()
            grid.setHorizontalSpacing(40)
            grid.setVerticalSpacing(2)
            for i, (k, v) in enumerate(c.figures):
                kl = QLabel(k)
                kl.setObjectName("figLabel")
                grid.addWidget(kl, 0, i)
                vl = QLabel(v)
                vl.setObjectName("fig")
                vl.setTextInteractionFlags(Qt.TextSelectableByMouse)
                if k == "Result so far":
                    vl.setStyleSheet(f"color: {GREEN if v.startswith('+') else RED if v.startswith('-') else INK};")
                grid.addWidget(vl, 1, i)
            grid.setColumnStretch(len(c.figures), 1)
            lay.addSpacing(4)
            lay.addLayout(grid)
            lay.addSpacing(4)
        if c.note:
            lay.addWidget(label(c.note, "muted"))

        # step-by-step explanation: open for slips that need action, folded away for the others.
        # The lines go straight into the card (a box inside the card makes Qt cut wrapped lines short).
        lay.addWidget(rule())
        self.steps = [label(f"<span style='color:{MUTED}'>{i}.</span>&nbsp; {s}", "secondary")
                      for i, s in enumerate(c.steps, 1)]
        for st in self.steps:
            lay.addWidget(st)
        row = QHBoxLayout()
        row.setSpacing(24)
        self.toggle = button("", "linkButton")
        self.toggle.clicked.connect(self.flip)
        row.addWidget(self.toggle)
        b = button("About this strategy", "linkButton")
        b.clicked.connect(lambda: state.go.emit("strategies", c.strategy_key))
        row.addWidget(b)
        b2 = button("How has it done? See past results", "linkButton")
        b2.clicked.connect(lambda: state.go.emit("whatif", {"ticker": c.ticker, "strategy": c.strategy_key}))
        row.addWidget(b2)
        row.addStretch()
        lay.addLayout(row)
        self.set_open(c.actionable)

    def set_open(self, on: bool):
        self.open = on
        for st in self.steps:
            st.setVisible(on)
        self.toggle.setText("Hide the step-by-step explanation" if on else "Show the step-by-step explanation")

    def flip(self):
        self.set_open(not self.open)


class QuietRow(QFrame):
    """'Nothing to do' in one line, so the page is not filled with empty slips."""

    def __init__(self, c: Card, show_market: bool):
        super().__init__()
        lay = QHBoxLayout(self)
        lay.setContentsMargins(4, 0, 4, 0)
        lay.setSpacing(16)
        n = QLabel(c.market if show_market else c.strategy)
        n.setMinimumWidth(320)
        n.setMinimumHeight(32)
        lay.addWidget(n)
        lay.addWidget(label(c.strategy if show_market else (c.note or "No trade today"), "muted", wrap=False), 1)


class TodayPage(QScrollArea):
    def __init__(self, state):
        super().__init__()
        self.state = state
        self.setWidgetResizable(True)
        w, lay = page_widget()
        lay.setSpacing(16)
        self.setWidget(w)
        lay.addLayout(heading_row("What to do today", "How to read this page", ACTIONS_HELP))
        intro = label("Choose a market to see what every strategy says to do with it now. Type to search, for "
                      "example 'gold' or 'bitcoin'. Or choose All popular markets to see them all at once.", "lead")
        intro.setMaximumWidth(860)
        lay.addWidget(intro)

        row = QHBoxLayout()
        row.setSpacing(12)
        row.addWidget(QLabel("Market"))
        self.picker = MarketPicker(state.prefs)
        self.picker.setMinimumWidth(380)
        row.addWidget(self.picker)
        row.addSpacing(16)
        row.addWidget(QLabel("Strategy"))
        self.strat = QComboBox()
        self.strat.addItem("All strategies", "")
        for s in STRATEGIES:
            if not s.benchmark:
                self.strat.addItem(s.name, s.key)
        self.strat.setMinimumWidth(280)
        row.addWidget(self.strat)
        row.addStretch()
        lay.addLayout(row)

        self.summary = label("", "secondary")
        lay.addWidget(self.summary)
        self.progress = QProgressBar()
        self.progress.setMaximum(0)
        self.progress.setTextVisible(False)
        self.progress.hide()
        lay.addWidget(self.progress)
        self.cards_box = QVBoxLayout()
        self.cards_box.setSpacing(12)
        lay.addLayout(self.cards_box)
        lay.addStretch()
        self.job: ProcJob | None = None
        self.cards: list[Card] = []
        self.shown = 0
        self.picker.currentIndexChanged.connect(self.reload)
        self.strat.currentIndexChanged.connect(self.reload)
        state.summary_changed.connect(self.reload)
        self._shown = False
        self.loaded_key = None

    def on_show(self, arg=None):
        self.picker.reload(keep=arg if isinstance(arg, str) else self.state.market)
        if not self._shown or self.picker.current() != self.loaded_key:
            self._shown = True
            self.reload()

    def _clear(self):
        while self.cards_box.count():
            it = self.cards_box.takeAt(0)
            if it.widget():
                it.widget().deleteLater()

    def reload(self):
        if self.job is not None:
            self.job.cancel()
            self.job = None
        self._clear()
        self.progress.hide()
        cur = self.picker.current()
        self.loaded_key = cur
        if cur:
            self.state.market = cur
        tickers = self.picker.tickers()
        if not tickers:
            self.summary.setText("You have not starred any markets yet. Go to Markets and click the star next to the "
                                 "markets you care about.")
            return
        mk = self.state.markets
        if self.picker.is_group() or all(t in mk for t in tickers):
            self.show_cards(self.cards_from_summary(tickers), self.picker.is_group())
            return
        self.summary.setText("Working out what each strategy says...")
        self.progress.show()
        self.job = ProcJob(engine.market_cards, [(tickers[0], self.state.token)], "Working out...")
        self.job.done.connect(self._single_done)
        self.job.failed.connect(lambda m: self._message("Could not work this out: " + m.split("\n")[0]))
        self.job.start()

    def _message(self, text):
        self.job = None
        self.progress.hide()
        self.summary.setText(text)

    def _single_done(self, out):
        self.job = None
        self.progress.hide()
        cards = out[0] if out else None
        if not cards:
            self._message("There are no saved prices for this market yet. Go to Home and press Update prices now.")
            return
        key = self.strat.currentData()
        self.show_cards([c for c in cards if c.strategy_key != "buy_hold" and (not key or c.strategy_key == key)],
                        False)

    def cards_from_summary(self, tickers) -> list[Card]:
        mk = self.state.markets
        key = self.strat.currentData()
        cards = []
        for t in tickers:
            for k, c in mk.get(t, {}).get("cards", {}).items():
                if k != "buy_hold" and (not key or k == key):
                    cards.append(c)
        return cards

    def show_cards(self, cards: list[Card], group: bool):
        self.group = group
        order = {"NEW": 0, "REVERSE": 0, "CLOSE": 1, "HOLD": 2, "WAIT": 3}
        cards.sort(key=lambda c: (order.get(c.action, 9), c.market, c.strategy))
        self.cards = cards
        n_do = sum(c.actionable for c in cards)
        n_hold = sum(c.action == "HOLD" for c in cards)
        n_wait = len(cards) - n_do - n_hold
        when = next((c.when for c in cards if c.when), "")
        if not self.state.markets and group:
            self.summary.setText("Prices are still being downloaded. This page fills in as soon as that is finished.")
            return
        what = ("" if not cards else
                f"{n_do} to do today, {n_hold} to keep holding, {n_wait} with nothing to do. {when}")
        self.summary.setText(what)
        self.shown = 0
        self.current_section = None
        self.more_btn = None
        if not cards:
            self.cards_box.addWidget(label("Nothing needs doing today for this choice.", "muted"))
            return
        self.show_more()

    def show_more(self):
        """Adds the next batch of slips (adding hundreds at once would make the page slow)."""
        if self.more_btn is not None:
            self.more_btn.deleteLater()
            self.more_btn = None
        titles = {0: "Do something today", 1: "Do something today", 2: "Keep holding", 3: "Nothing to do"}
        order = {"NEW": 0, "REVERSE": 0, "CLOSE": 1, "HOLD": 2, "WAIT": 3}
        counts: dict[str, int] = {}
        for c in self.cards:
            t = titles[order.get(c.action, 3)]
            counts[t] = counts.get(t, 0) + 1
        end = min(len(self.cards), self.shown + PAGE_SIZE)
        for c in self.cards[self.shown:end]:
            sec = titles[order.get(c.action, 3)]
            if sec != self.current_section:
                self.current_section = sec
                head = label(f"{sec} <span style='color:{MUTED}'>&nbsp;{counts[sec]}</span>", "h2")
                if self.cards_box.count():
                    self.cards_box.addSpacing(16)
                self.cards_box.addWidget(head)
            if c.action == "WAIT":
                self.cards_box.addWidget(QuietRow(c, self.group))
            else:
                self.cards_box.addWidget(OrderSlip(c, self.state, self.group))
        self.shown = end
        left = len(self.cards) - self.shown
        if left > 0:
            self.more_btn = button(f"Show {min(left, PAGE_SIZE)} more (of {left} left)")
            self.more_btn.clicked.connect(self.show_more)
            self.cards_box.addWidget(self.more_btn)
