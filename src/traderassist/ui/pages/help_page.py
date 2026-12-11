"""Help & glossary: every word explained, and how to place a trade in the HFM app."""
from __future__ import annotations

import re

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QListWidget, QListWidgetItem, QVBoxLayout, QWidget

from ... import GITHUB_REPO, __version__
from ..common import heading_row, page_widget, rich_browser

HELP_HTML = f"""
<h2>Getting started in 5 steps</h2>
<ol>
<li><b>Let the prices download.</b> When you open the app it downloads the newest daily prices by itself (Home shows
the progress). You need an internet connection.</li>
<li><b>Read the scorecard.</b> Open <b>Which strategies work?</b> to see which strategies have made money over the
years after costs, and which have not.</li>
<li><b>Try the calculator.</b> Open <b>What if I had started on...?</b>, pick a date (for example a year ago), an amount
and a market, and press <b>Calculate</b>. You see how each strategy would have done, trade by trade.</li>
<li><b>Pick one strategy and one or a few markets.</b> Star your markets on the <b>Markets</b> page.</li>
<li><b>Each day, open What to do today</b> and do what the cards say - first on a free <b>demo account</b>.</li>
</ol>

<h2>Glossary: every word explained</h2>
<dl>
<dt><b>Market</b></dt><dd>Something you can trade: gold, oil, a currency pair, a stock index, Bitcoin, a company's
shares.</dd>
<dt><b>Price</b>, <b>open</b>, <b>close</b></dt><dd>Every trading day has an <i>opening</i> price (the first price of
the day) and a <i>closing</i> price (the last). This app makes its decisions with closing prices and trades at the
next opening price.</dd>
<dt><b>BUY</b> (also "long")</dt><dd>A trade that makes money if the price goes up and loses money if it goes
down.</dd>
<dt><b>SELL</b> (also "short")</dt><dd>A trade that makes money if the price goes <b>down</b> and loses money if it goes
up. With HFM you can sell without owning the market first - you just press <i>Sell</i>.</dd>
<dt><b>Close a trade</b></dt><dd>End it. The difference between the price you got in at and the price you got out
at becomes your profit or loss.</dd>
<dt><b>Stop loss</b></dt><dd>A price you set when you open a trade. If the market reaches it, the broker closes your
trade automatically, so the loss cannot keep growing. If the market jumps past it (for example over a weekend), the
trade closes at the next available price, which can be worse.</dd>
<dt><b>Take profit</b></dt><dd>A price at which the trade closes automatically in profit. The strategies in this app do
<b>not</b> use one: they close trades by their own rules, so leave it empty.</dd>
<dt><b>Spread</b></dt><dd>The small difference between the price you can buy at and the price you can sell at. It is
how the broker earns money, and it is a cost on every trade. The app includes it.</dd>
<dt><b>Overnight fee</b> (also "swap")</dt><dd>A small fee (sometimes a small payment) for keeping a trade open past the
end of the day. The app includes an estimate.</dd>
<dt><b>Leverage</b> / <b>margin</b></dt><dd>Brokers let you open trades much bigger than the money in your account -
in effect borrowing. Profits <b>and losses</b> are multiplied. The calculator in this app assumes <b>no borrowing</b>.
</dd>
<dt><b>Lot</b> / <b>volume</b></dt><dd>How big a trade is in the HFM app. See "How big should my trade be?" below.</dd>
<dt><b>Demo account</b></dt><dd>A free practice account with pretend money. Everything works like the real thing, but
you cannot lose real money. Always practise here first.</dd>
<dt><b>Strategy</b></dt><dd>A fixed set of rules that says when to buy, sell and close. Following the rules exactly,
without second-guessing, is what the results in this app assume.</dd>
<dt><b>Average (moving average)</b></dt><dd>The average closing price of the last N days, recalculated every day. It
smooths out the day-to-day noise.</dd>
<dt><b>ATR</b></dt><dd>"Average True Range": how much the price typically moves in one day. Used to set stop losses at
a sensible distance.</dd>
<dt><b>Biggest drop</b></dt><dd>The largest fall of your money from a high point to a later low point. It shows the
worst stretch you would have had to sit through.</dd>
<dt><b>Buy and hold</b></dt><dd>Buying once and keeping it. Shown everywhere as the yardstick.</dd>
</dl>

<h2>How to place a trade in the HFM app</h2>
<p>The exact buttons can look a little different depending on your version of the app, but the steps are:</p>
<ol>
<li>Open the HFM app and log in. Check at the top whether you are on your <b>demo</b> or <b>real</b> account.</li>
<li>Tap the search (magnifying glass) and type the <b>HFM name</b> shown on the card - for example <b>XAUUSD</b> for
gold, <b>EURUSD</b> for euro/dollar, <b>BTCUSD</b> for Bitcoin.</li>
<li>Tap the market, then <b>Buy</b> or <b>Sell</b>, exactly as the card says.</li>
<li>Choose the <b>volume</b> (size) - see the next section.</li>
<li>Turn on <b>Stop Loss</b> and type the stop-loss price from the card. Leave Take Profit empty.</li>
<li>Check everything and confirm. The trade now appears under your open positions.</li>
<li>When the app later says <b>CLOSE</b>, open your positions, tap the trade and choose <b>Close</b>.</li>
</ol>

<h2>How big should my trade be?</h2>
<p>The calculator assumes each trade is worth a share of your money (100% by default) with <b>no borrowing</b>. To
match that, the <b>value</b> of a trade should be about the amount of money you want in it.</p>
<p>A trade's value = volume (lots) x contract size x price. The contract size depends on the market (for example,
1 lot of gold is usually 100 ounces; 1 lot of EUR/USD is usually 100,000 euros). HFM shows the contract size in the
market's details ("Specification"), and the order screen shows how much margin a trade needs.</p>
<p><b>Example:</b> with $1,000 and gold at $4,000 an ounce, a trade worth $1,000 is a quarter of an ounce. If the
smallest volume HFM allows (often 0.01 lots = 1 ounce, worth $4,000) is bigger than that, then any trade is
<b>bigger than your money</b> - you would be borrowing, and both profits and losses would be about 4 times bigger than
the calculator shows. Smaller markets or more money avoid this.</p>
<p>If you are unsure, use a demo account until you understand exactly how big your trades are.</p>

<h2>Why past results don't guarantee future ones</h2>
<ul>
<li>Markets change. A pattern that worked for 20 years can stop working, especially after many people learn about
it.</li>
<li>With many strategies and many markets, some look great by pure luck. The <b>luck check</b> on the scorecard tells
you how many.</li>
<li>Real trading has extra frictions: prices that jump past stop losses, different prices at your broker, fees that
change, and the hardest part - following the rules when you are losing.</li>
</ul>

<h2>Common questions</h2>
<dl>
<dt><b>Do I need MetaTrader 5?</b></dt><dd>No. Everything works without it. MT5 is only needed for the optional
advanced tools page.</dd>
<dt><b>Does the app place trades for me?</b></dt><dd>No. You place every trade yourself in the HFM app. (The optional
MT5 tools have a Place trade button, but nothing happens until you click it.)</dd>
<dt><b>Where do the prices come from?</b></dt><dd>Free public data from Yahoo Finance. They can differ slightly from
HFM's prices. Only market names are sent to get them; nothing about you.</dd>
<dt><b>When should I open the app?</b></dt><dd>Once a day, after the markets close (in Rwanda, late evening or the next
morning), then act at the next opening.</dd>
<dt><b>What happens if I miss a day?</b></dt><dd>Open the app and look at the cards: KEEP cards show the trades you
should have, CLOSE cards the ones to end. Your prices will be a little different from the app's history.</dd>
<dt><b>Where is my data stored?</b></dt><dd>Prices and settings are stored on this computer only. Excel files are saved
where you choose.</dd>
</dl>

<h2>Important</h2>
<p>TraderAssist is a free tool, <b>not financial advice</b>. Its authors are not licensed advisers. Trading with leverage
is high risk and most retail traders lose money. Only trade with money you can afford to lose.</p>
<p class='muted'>TraderAssist {__version__}. Updates: https://github.com/{GITHUB_REPO}/releases</p>
"""


SECTIONS = re.findall(r"<h2>(.*?)</h2>", HELP_HTML)


def _anchored(html_text: str) -> str:
    n = iter(range(len(SECTIONS)))
    return re.sub(r"<h2>", lambda m: f"<a name='s{next(n)}'></a><h2>", html_text)


class HelpPage(QWidget):
    def __init__(self, state):
        super().__init__()
        w, lay = page_widget()
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(w)
        lay.addLayout(heading_row("Help & glossary"))
        row = QHBoxLayout()
        row.setSpacing(16)
        self.toc = QListWidget()
        self.toc.setFixedWidth(320)
        self.toc.setWordWrap(True)
        self.toc.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.toc.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        for t in SECTIONS:
            self.toc.addItem(QListWidgetItem(t))
        row.addWidget(self.toc, 0, Qt.AlignTop)
        self.toc.setFixedHeight(sum(self.toc.sizeHintForRow(i) for i in range(len(SECTIONS))) + 24)
        self.tb = rich_browser(_anchored(HELP_HTML))
        row.addWidget(self.tb, 1)
        lay.addLayout(row, 1)
        self.toc.currentRowChanged.connect(lambda i: self.tb.scrollToAnchor(f"s{i}") if i >= 0 else None)

    def on_show(self, arg=None):
        pass
