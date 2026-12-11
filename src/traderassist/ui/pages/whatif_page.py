"""'What if I had started on...?' - follow every strategy from a chosen date with a chosen amount."""
from __future__ import annotations

from datetime import date

import pandas as pd
from PySide6.QtCharts import QChart, QChartView, QDateTimeAxis, QLineSeries, QValueAxis
from PySide6.QtCore import QDate, QDateTime, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (QAbstractItemView, QDateEdit, QDoubleSpinBox, QFileDialog, QGridLayout,
                               QHBoxLayout, QHeaderView, QLabel, QMessageBox, QProgressBar, QScrollArea,
                               QSpinBox, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from openpyxl.utils import get_column_letter

from ...config import documents_dir
from ...daily import engine
from ...daily.markets import BY_TICKER
from ...daily.strategies import STRATEGIES
from ...daily.whatif import WhatIf, combine, follow
from ..common import (GREEN, RED, Job, MarketPicker, button, color_for, heading_row, label, money,
                      page_widget)

HELP = """
<p>This calculator answers: <i>"If I had started following a strategy on this date, with this much money,
how much would I have today?"</i></p>
<p><b>How the money is used.</b> Every time a strategy opens a trade, it uses the share of your money you choose
(100% = all of it; 50% = half, the other half waits as cash). It never borrows. After a winning trade you have more
money, so the next trade is a bit bigger; after a losing trade it is a bit smaller.</p>
<p><b>Trading costs are included</b>: the broker's spread (the small difference between the buy and sell price),
a little extra for price slippage, and the overnight fee charged for keeping trades open.</p>
<p><b>If a trade was already open on your start date</b>, you join it at that day's opening price, because on that
day the app would have told you to hold it.</p>
<p><b>"All popular markets"</b> splits your money equally between the markets, and each part follows the strategy
on its own market. Markets with no prices that far back keep their part as cash until their prices begin.</p>
<p><b>Biggest drop</b> is the largest fall of your money from a high point to a later low point along the way.
It shows how painful the strategy would have felt: a 40% drop means $1,000 fell to $600 at some point.</p>
<p><b>Remember:</b> this shows what <i>would have</i> happened. The future can be very different.</p>
"""

COLS = ["Strategy", "Money today", "Profit / loss", "%", "Trades", "Won", "Lost", "Biggest drop", "vs. buy & hold"]
TCOLS = ["Market", "Trade", "Opened", "Price in", "Closed", "Price out", "Money in", "Profit / loss", "%", "How it closed"]


def _calc(tickers, start, money, share, progress):
    got = engine.get_markets(tickers, progress=progress)
    if not got:
        return {}
    each = money / len(tickers)
    out = {}
    for s in STRATEGIES:
        parts = []
        for t in tickers:
            if t in got:
                res, A, _ = got[t]
                parts.append(follow(res[s.key], A, start, each, share))
            else:
                parts.append(WhatIf(each, each, pd.Series(dtype=float)))
        out[s.key] = combine(parts, money) if len(parts) > 1 else parts[0]
    return out


def _item(text, color=None, align=Qt.AlignRight | Qt.AlignVCenter, sort=None):
    it = QTableWidgetItem(text)
    it.setTextAlignment(align)
    if color:
        it.setForeground(QColor(color))
    if sort is not None:
        it.setData(Qt.UserRole, sort)
    return it


class WhatIfPage(QScrollArea):
    def __init__(self, state):
        super().__init__()
        self.state = state
        self.results: dict[str, WhatIf] = {}
        self.params = None
        self.job = None
        self.setWidgetResizable(True)
        w, lay = page_widget()
        self.setWidget(w)
        lay.addLayout(heading_row("What if I had started on...?", "How does this calculator work?", HELP))
        lay.addWidget(label("Fill in the boxes and press <b>Calculate</b>. You will see, for every strategy, how much "
                            "money you would have today if you had done exactly what it said from that day on.",
                            "muted"))
        p = state.prefs
        grid = QGridLayout()
        grid.addWidget(QLabel("I would have started on:"), 0, 0)
        self.date = QDateEdit()
        self.date.setCalendarPopup(True)
        self.date.setDisplayFormat("dd MMM yyyy")
        self.date.setMinimumDate(QDate(1970, 1, 1))
        self.date.setMaximumDate(QDate.currentDate().addDays(-1))
        saved = p.get("whatif_date")
        self.date.setDate(QDate.fromString(saved, "yyyy-MM-dd") if saved else QDate.currentDate().addYears(-1))
        grid.addWidget(self.date, 0, 1)
        grid.addWidget(label("Click the arrow to open a calendar.", "muted"), 0, 2)
        grid.addWidget(QLabel("With this much money ($):"), 1, 0)
        self.money = QDoubleSpinBox()
        self.money.setRange(10, 100_000_000)
        self.money.setDecimals(2)
        self.money.setGroupSeparatorShown(True)
        self.money.setValue(float(p.get("whatif_money", 1000)))
        grid.addWidget(self.money, 1, 1)
        grid.addWidget(QLabel("Share of my money in each trade (%):"), 2, 0)
        self.share = QSpinBox()
        self.share.setRange(1, 100)
        self.share.setValue(int(p.get("whatif_share", 100)))
        grid.addWidget(self.share, 2, 1)
        grid.addWidget(label("100% = all of it. A smaller share means smaller profits and smaller losses.", "muted"), 2, 2)
        grid.addWidget(QLabel("Market:"), 3, 0)
        self.picker = MarketPicker(state.prefs)
        grid.addWidget(self.picker, 3, 1, 1, 2)
        grid.setColumnStretch(2, 1)
        lay.addLayout(grid)
        row = QHBoxLayout()
        self.btn = button("Calculate", "bigButton")
        self.btn.clicked.connect(self.calculate)
        row.addWidget(self.btn)
        self.btn_xl = button("Save to Excel")
        self.btn_xl.setEnabled(False)
        self.btn_xl.clicked.connect(self.save_excel)
        row.addWidget(self.btn_xl)
        row.addStretch()
        lay.addLayout(row)
        self.progress = QProgressBar()
        self.progress.hide()
        lay.addWidget(self.progress)
        self.headline = label("", "note")
        self.headline.hide()
        lay.addWidget(self.headline)

        self.table = QTableWidget(0, len(COLS))
        self.table.setHorizontalHeaderLabels(COLS)
        self.table.verticalHeader().hide()
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setMinimumHeight(390)
        self.table.itemSelectionChanged.connect(self.show_selected)
        lay.addWidget(self.table)
        self.table_hint = label("Click a strategy in the table to see its chart and every trade it made.", "muted")
        lay.addWidget(self.table_hint)

        self.chart = QChart()
        self.chart.legend().setAlignment(Qt.AlignBottom)
        self.chart_view = QChartView(self.chart)
        self.chart_view.setRenderHint(QPainter.Antialiasing)
        self.chart_view.setBackgroundBrush(QColor("#F6F7F9"))
        self.chart_view.setStyleSheet("border: none;")
        self.chart_view.setMinimumHeight(360)
        lay.addWidget(self.chart_view)
        self.trades_title = label("", "h2")
        lay.addWidget(self.trades_title)
        self.trades = QTableWidget(0, len(TCOLS))
        self.trades.setHorizontalHeaderLabels(TCOLS)
        self.trades.verticalHeader().hide()
        self.trades.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.trades.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.trades.horizontalHeader().setStretchLastSection(True)
        self.trades.setMinimumHeight(360)
        lay.addWidget(self.trades)
        for wdg in (self.table, self.table_hint, self.chart_view, self.trades_title, self.trades):
            wdg.hide()

    def on_show(self, arg=None):
        self.picker.reload()
        if isinstance(arg, dict) and arg.get("ticker"):
            i = self.picker.findData(arg["ticker"])
            if i >= 0:
                self.picker.setCurrentIndex(i)
            self.calculate()

    # ------------------------------------------------------------------ calculate
    def calculate(self):
        if self.job is not None:
            return
        tickers = self.picker.tickers()
        if not tickers:
            QMessageBox.information(self, "No markets", "You have not starred any markets yet. Choose another "
                                    "market, or star some on the Markets page.")
            return
        start = self.date.date().toPython()
        p = self.state.prefs
        p.set("whatif_date", start.isoformat())
        p.set("whatif_money", self.money.value())
        p.set("whatif_share", self.share.value())
        what = (self.picker.currentText().replace("★ ", "") if self.picker.is_group()
                else BY_TICKER[tickers[0]].name)
        self.params = (tickers, pd.Timestamp(start), self.money.value(), self.share.value() / 100.0, what)
        self.btn.setEnabled(False)
        self.progress.setMaximum(0)
        self.progress.show()
        self.job = Job(_calc, *self.params[:4], with_progress=True)
        self.job.progress.connect(self._progress)
        self.job.done.connect(self._done)
        self.job.failed.connect(self._failed)
        self.job.start()

    def _progress(self, msg, done, total):
        self.progress.setMaximum(total)
        self.progress.setValue(done)
        self.progress.setFormat(msg)

    def _failed(self, msg):
        self.job = None
        self.btn.setEnabled(True)
        self.progress.hide()
        QMessageBox.warning(self, "Could not calculate", msg.split("\n\n")[0])

    def _done(self, res):
        self.job = None
        self.btn.setEnabled(True)
        self.progress.hide()
        if not res:
            QMessageBox.information(self, "No prices yet", "There are no saved prices for this choice yet. Go to "
                                    "Home and press 'Update prices now', then try again.")
            return
        self.results = res
        self.fill_table()

    def fill_table(self):
        tickers, start, money0, share, what = self.params
        hold = self.results["buy_hold"]
        rows = sorted(STRATEGIES, key=lambda s: -self.results[s.key].final_money)
        self.table.setSortingEnabled(False)
        self.table.setRowCount(len(rows))
        for r, s in enumerate(rows):
            w = self.results[s.key]
            name = s.name + ("  (yardstick)" if s.benchmark else "")
            it = _item(name, align=Qt.AlignLeft | Qt.AlignVCenter)
            it.setData(Qt.UserRole, s.key)
            if s.benchmark:
                f = it.font()
                f.setBold(True)
                it.setFont(f)
            self.table.setItem(r, 0, it)
            self.table.setItem(r, 1, _item(money(w.final_money)))
            self.table.setItem(r, 2, _item(money(w.profit, True), color_for(w.profit)))
            self.table.setItem(r, 3, _item(f"{w.pct:+.1f}%", color_for(w.profit)))
            self.table.setItem(r, 4, _item(str(len(w.trades))))
            self.table.setItem(r, 5, _item(str(w.wins)))
            self.table.setItem(r, 6, _item(str(w.losses)))
            self.table.setItem(r, 7, _item(f"-{w.biggest_drop:.0f}%"))
            if s.benchmark:
                cmp_txt, col = "-", None
            else:
                diff = w.final_money - hold.final_money
                cmp_txt = (f"{money(abs(diff))} {'better' if diff > 0 else 'worse'}")
                col = color_for(diff)
            self.table.setItem(r, 8, _item(cmp_txt, col))
        best = next(s for s in rows if not s.benchmark)
        bw = self.results[best.key]
        beat = sum(1 for s in STRATEGIES if not s.benchmark and self.results[s.key].final_money > hold.final_money)
        n_strat = sum(1 for s in STRATEGIES if not s.benchmark)
        first_day = min((w.curve.index[0] for w in self.results.values() if not w.curve.empty), default=start)
        late = (f" (prices only start on {first_day:%d %b %Y}, so the calculation starts then)"
                if first_day.normalize() > start.normalize() + pd.Timedelta(days=7) else "")
        self.headline.setText(
            f"Starting with <b>{money(money0)}</b> on <b>{start:%d %B %Y}</b>{late}, using {share * 100:.0f}% of your "
            f"money per trade, on <b>{what}</b>:<br>"
            f"Best strategy: <b>{best.name}</b> - you would have <b style='color:{color_for(bw.profit)}'>"
            f"{money(bw.final_money)}</b> today ({bw.pct:+.1f}%).<br>"
            f"Just buying and holding would have given <b style='color:{color_for(hold.profit)}'>"
            f"{money(hold.final_money)}</b> ({hold.pct:+.1f}%). "
            f"{beat} of {n_strat} strategies did better than that.")
        self.headline.show()
        for wdg in (self.table, self.table_hint, self.chart_view, self.trades_title, self.trades):
            wdg.show()
        self.btn_xl.setEnabled(True)
        self.table.selectRow(next(r for r, s in enumerate(rows) if not s.benchmark))

    def selected_key(self) -> str | None:
        r = self.table.currentRow()
        it = self.table.item(r, 0) if r >= 0 else None
        return it.data(Qt.UserRole) if it else None

    def show_selected(self):
        key = self.selected_key()
        if not key or key not in self.results:
            return
        name = next(s.name for s in STRATEGIES if s.key == key)
        w = self.results[key]
        self.draw_chart(name, w, self.results["buy_hold"] if key != "buy_hold" else None)
        self.trades_title.setText(f"Every trade of '{name}' ({len(w.trades)})")
        self.fill_trades(w)

    # ------------------------------------------------------------------ chart + trades
    def draw_chart(self, name, w: WhatIf, hold: WhatIf | None):
        self.chart.removeAllSeries()
        for ax in self.chart.axes():
            self.chart.removeAxis(ax)
        self.chart.setTitle(f"Your money day by day: {name}")
        x = QDateTimeAxis()
        x.setFormat("MMM yyyy")
        y = QValueAxis()
        y.setLabelFormat("$%.0f")
        self.chart.addAxis(x, Qt.AlignBottom)
        self.chart.addAxis(y, Qt.AlignLeft)
        lo, hi = float("inf"), float("-inf")
        for curve, label_txt, color, width in ((w.curve, name, "#1F6FEB", 2.5),
                                               (hold.curve if hold else None, "Just buy and hold", "#9AA5B1", 1.5)):
            if curve is None or curve.empty:
                continue
            step = max(1, len(curve) // 1500)
            c = curve.iloc[::step]
            if c.index[-1] != curve.index[-1]:
                c = pd.concat([c, curve.iloc[-1:]])
            ser = QLineSeries()
            ser.setName(label_txt)
            for ts, v in c.items():
                ser.append(QDateTime(ts.to_pydatetime()).toMSecsSinceEpoch(), float(v))
            pen = QPen(QColor(color))
            pen.setWidthF(width)
            ser.setPen(pen)
            self.chart.addSeries(ser)
            ser.attachAxis(x)
            ser.attachAxis(y)
            lo, hi = min(lo, float(c.min())), max(hi, float(c.max()))
        if lo < hi:
            pad = (hi - lo) * 0.05
            y.setRange(max(0.0, lo - pad), hi + pad)

    def fill_trades(self, w: WhatIf):
        trades = list(reversed(w.trades))
        self.trades.setRowCount(len(trades))
        for r, t in enumerate(trades):
            col = GREEN if t.direction == "BUY" else RED
            vals = [
                _item(t.market, align=Qt.AlignLeft | Qt.AlignVCenter),
                _item(t.direction + (" (joined)" if t.joined else ""), col, Qt.AlignLeft | Qt.AlignVCenter),
                _item(f"{t.entry_date:%d %b %Y}"),
                _item(_px(t.entry_price)),
                _item(f"{t.exit_date:%d %b %Y}" if t.exit_date is not None else "still open"),
                _item(_px(t.exit_price)),
                _item(money(t.invested)),
                _item(money(t.profit, True), color_for(t.profit)),
                _item(f"{t.pct:+.2f}%", color_for(t.profit)),
                _item(t.reason, align=Qt.AlignLeft | Qt.AlignVCenter),
            ]
            for c, it in enumerate(vals):
                self.trades.setItem(r, c, it)
        if trades:
            self.trades.setToolTip("'Joined' means the trade was already open on your start date; you join it at "
                                   "that day's opening price. 'Still open' trades are valued at the latest closing "
                                   "price.")

    # ------------------------------------------------------------------ Excel
    def save_excel(self):
        if not self.results:
            return
        tickers, start, money0, share, what = self.params
        default = documents_dir() / f"TraderAssist what-if from {start:%Y-%m-%d}.xlsx"
        path, _ = QFileDialog.getSaveFileName(self, "Save to Excel", str(default), "Excel files (*.xlsx)")
        if not path:
            return
        try:
            write_excel(path, self.results, self.params)
        except PermissionError:
            QMessageBox.warning(self, "Could not save", "The file could not be saved. If it is open in Excel, close "
                                "it first and try again.")
            return
        except Exception as e:
            QMessageBox.warning(self, "Could not save", f"The file could not be saved: {e}")
            return
        QMessageBox.information(self, "Saved", f"Saved to:\n{path}\n\nOpen it with Excel (or Google Sheets).")


def _px(x: float) -> str:
    from ...daily.strategies import _p
    return _p(x)


def write_excel(path, results: dict[str, WhatIf], params) -> None:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill

    tickers, start, money0, share, what = params
    wb = Workbook()
    ws = wb.active
    ws.title = "Summary"
    bold = Font(bold=True)
    head = PatternFill("solid", fgColor="DDE5F0")
    ws["A1"] = "TraderAssist - what if I had started on..."
    ws["A1"].font = Font(bold=True, size=14)
    info = [("Start date", start.date()), ("Starting money ($)", money0), ("Share of money per trade", f"{share * 100:.0f}%"),
            ("Market(s)", what), ("Made on", date.today()),
            ("Note", "Past results do not guarantee future results. Trading costs are included. Not financial advice.")]
    for i, (k, v) in enumerate(info, 3):
        ws.cell(i, 1, k).font = bold
        ws.cell(i, 2, v)
    r0 = 3 + len(info) + 1
    hdr = ["Strategy", "Money today ($)", "Profit / loss ($)", "Profit / loss (%)", "Trades", "Won", "Lost", "Biggest drop (%)"]
    for c, h in enumerate(hdr, 1):
        cell = ws.cell(r0, c, h)
        cell.font, cell.fill = bold, head
    names = {s.key: s.name for s in STRATEGIES}
    for r, (k, w) in enumerate(sorted(results.items(), key=lambda kv: -kv[1].final_money), r0 + 1):
        for c, v in enumerate([names[k], round(w.final_money, 2), round(w.profit, 2), round(w.pct, 2), len(w.trades),
                               w.wins, w.losses, round(-w.biggest_drop, 2)], 1):
            ws.cell(r, c, v)
    _widths(ws, [44, 16, 18, 18, 10, 8, 8, 16])

    for s in STRATEGIES:
        w = results.get(s.key)
        if w is None:
            continue
        sh = wb.create_sheet(_sheet_name(s.name))
        cols = ["Market", "Trade", "Joined on start date", "Opened", "Price in", "Closed", "Price out", "Stop loss",
                "Money in ($)", "Profit / loss ($)", "Profit / loss (%)", "How it closed", "Running total ($)"]
        for c, h in enumerate(cols, 1):
            cell = sh.cell(1, c, h)
            cell.font, cell.fill = bold, head
            cell.alignment = Alignment(wrap_text=True)
        running = money0
        for r, t in enumerate(w.trades, 2):
            running += t.profit
            vals = [t.market, t.direction, "yes" if t.joined else "", t.entry_date.date(), t.entry_price,
                    t.exit_date.date() if t.exit_date is not None else "still open", t.exit_price,
                    t.stop if t.stop is not None else "", round(t.invested, 2), round(t.profit, 2), round(t.pct, 3),
                    t.reason, round(running, 2)]
            for c, v in enumerate(vals, 1):
                sh.cell(r, c, v)
        sh.freeze_panes = "A2"
        _widths(sh, [22, 8, 10, 13, 12, 13, 12, 12, 13, 15, 15, 15, 15])
    wb.save(path)


def _sheet_name(name: str) -> str:
    for ch in '[]:*?/\\':
        name = name.replace(ch, "")
    return name[:31]


def _widths(ws, widths):
    for i, wd in enumerate(widths, 1):
        ws.column_dimensions[get_column_letter(i)].width = wd
