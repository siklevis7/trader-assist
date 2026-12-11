"""'What if I had started on...?' - follow every strategy from a chosen date with a chosen amount."""
from __future__ import annotations

from datetime import date

import pandas as pd
from PySide6.QtCharts import QChart, QChartView, QDateTimeAxis, QLineSeries, QValueAxis
from PySide6.QtCore import QDate, QDateTime, QMargins, Qt, QTimer
from PySide6.QtGui import QBrush, QColor, QPainter, QPen
from PySide6.QtWidgets import (QDateEdit, QDoubleSpinBox, QFileDialog, QGridLayout, QHBoxLayout, QLabel,
                               QMessageBox, QProgressBar, QScrollArea, QSpinBox, QVBoxLayout, QWidget)

from ...config import documents_dir
from ...daily import engine
from ...daily.markets import BY_TICKER
from ...daily.strategies import STRATEGIES
from ...daily.whatif import WhatIf, combine
from ..common import (ACCENT, CARD, GREEN, INK2, MUTED, RED, RULE, MarketPicker, button, card_frame, cell,
                      color_for, fast_table, fill_table, heading_row, label, mono_font, money, page_widget)
from ..procpool import ProcJob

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

COLS = ["Strategy", "Money today", "Profit / loss", "Change", "Trades", "Won", "Lost", "Biggest drop",
        "Compared with buy and hold"]
TCOLS = ["Market", "Trade", "Opened", "Price in", "Closed", "Price out", "Money in", "Profit / loss", "Change",
         "How it closed"]


def _combine_results(out: list, tickers: list[str], money_total: float) -> dict:
    """Joins the per-market results (from the helper processes) into one result per strategy."""
    each = money_total / len(tickers)
    got = [o for o in out if o]
    if not got:
        return {}
    res = {}
    for s in STRATEGIES:
        parts = [o[s.key] if o else WhatIf(each, each, pd.Series(dtype=float)) for o in out]
        res[s.key] = combine(parts, money_total) if len(parts) > 1 else parts[0]
    return res


def figure(title: str) -> tuple[QWidget, QLabel, QLabel]:
    w = QWidget()
    lay = QVBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(4)
    t = QLabel(title)
    t.setObjectName("figLabel")
    v = QLabel("")
    v.setObjectName("figBig")
    sub = label("", "muted")
    lay.addWidget(t)
    lay.addWidget(v)
    lay.addWidget(sub)
    return w, v, sub


class WhatIfPage(QScrollArea):
    def __init__(self, state):
        super().__init__()
        self.state = state
        self.results: dict[str, WhatIf] = {}
        self.params = None
        self.job: ProcJob | None = None
        self.want_strategy: str | None = None
        self.setWidgetResizable(True)
        w, lay = page_widget()
        lay.setSpacing(20)
        self.setWidget(w)
        lay.addLayout(heading_row("What if I had started on...?", "How does this calculator work?", HELP))
        intro = label("Fill in the four boxes and press Calculate. For every strategy you see how much money you "
                      "would have today if you had done exactly what it said from that day on.", "lead")
        intro.setMaximumWidth(860)
        lay.addWidget(intro)

        # --- the form
        p = state.prefs
        f, cl = card_frame(gap=16)
        grid = QGridLayout()
        grid.setHorizontalSpacing(24)
        grid.setVerticalSpacing(6)
        self.date = QDateEdit()
        self.date.setCalendarPopup(True)
        self.date.setDisplayFormat("dd MMM yyyy")
        self.date.setMinimumDate(QDate(1970, 1, 1))
        self.date.setMaximumDate(QDate.currentDate().addDays(-1))
        saved = p.get("whatif_date")
        self.date.setDate(QDate.fromString(saved, "yyyy-MM-dd") if saved else QDate.currentDate().addYears(-1))
        self.money = QDoubleSpinBox()
        self.money.setRange(10, 100_000_000)
        self.money.setDecimals(2)
        self.money.setGroupSeparatorShown(True)
        self.money.setPrefix("$ ")
        self.money.setValue(float(p.get("whatif_money", 1000)))
        self.share = QSpinBox()
        self.share.setRange(1, 100)
        self.share.setSuffix(" %")
        self.share.setValue(int(p.get("whatif_share", 100)))
        self.picker = MarketPicker(state.prefs)
        fields = [("I would have started on", self.date, "Click the arrow for a calendar"),
                  ("With this much money", self.money, "Any amount"),
                  ("Share of my money in each trade", self.share, "100% = all of it, no borrowing"),
                  ("Market", self.picker, "Type to search")]
        for c, (title, wdg, hint) in enumerate(fields):
            t = QLabel(title)
            t.setObjectName("figLabel")
            grid.addWidget(t, 0, c)
            wdg.setMinimumWidth(200 if c < 3 else 340)
            grid.addWidget(wdg, 1, c)
            grid.addWidget(label(hint, "muted", wrap=False), 2, c)
        grid.setColumnStretch(3, 1)
        cl.addLayout(grid)
        row = QHBoxLayout()
        row.setSpacing(12)
        self.btn = button("Calculate", "bigButton")
        self.btn.clicked.connect(self.calculate)
        row.addWidget(self.btn)
        self.btn_xl = button("Save to Excel")
        self.btn_xl.setEnabled(False)
        self.btn_xl.setToolTip("Saves the results and every trade to a spreadsheet you can open in Excel")
        self.btn_xl.clicked.connect(self.save_excel)
        row.addWidget(self.btn_xl)
        row.addStretch()
        cl.addLayout(row)
        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        self.progress.hide()
        cl.addWidget(self.progress)
        self.progress_msg = label("", "muted")
        self.progress_msg.hide()
        cl.addWidget(self.progress_msg)
        lay.addWidget(f)

        # --- results: three big figures
        self.results_box = QWidget()
        rl = QVBoxLayout(self.results_box)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(20)
        self.result_title = label("", "h2")
        rl.addWidget(self.result_title)
        figs = QHBoxLayout()
        figs.setSpacing(48)
        a, self.f_best, self.f_best_sub = figure("Best strategy")
        b, self.f_hold, self.f_hold_sub = figure("Just buying and holding")
        c, self.f_beat, self.f_beat_sub = figure("Strategies that beat buying and holding")
        for x in (a, b, c):
            figs.addWidget(x)
        figs.addStretch()
        rl.addLayout(figs)
        self.late = label("", "muted")
        rl.addWidget(self.late)

        self.table = fast_table(COLS, numeric={1, 2, 3, 4, 5, 6, 7, 8})
        self.table.setMinimumHeight(12 * 34 + 40)
        self.table.itemSelectionChanged.connect(self.show_selected)
        rl.addWidget(self.table)
        rl.addWidget(label("Click a strategy in the table to see its chart and every trade it made.", "muted"))

        cf, ccl = card_frame(gap=8)
        self.chart_title = label("", "h2")
        ccl.addWidget(self.chart_title)
        self.chart_sub = label("", "muted")
        ccl.addWidget(self.chart_sub)
        self.chart = QChart()
        self.chart.legend().hide()
        self.chart.setBackgroundBrush(QBrush(QColor(CARD)))
        self.chart.setBackgroundRoundness(0)
        self.chart.setMargins(QMargins(0, 8, 8, 0))
        self.chart_view = QChartView(self.chart)
        self.chart_view.setRenderHint(QPainter.Antialiasing)
        self.chart_view.setStyleSheet("background: transparent; border: none;")
        self.chart_view.setMinimumHeight(340)
        ccl.addWidget(self.chart_view)
        rl.addWidget(cf)

        self.trades_title = label("", "h2")
        rl.addWidget(self.trades_title)
        self.trades = fast_table(TCOLS, numeric={2, 3, 4, 5, 6, 7, 8}, min_height=380)
        rl.addWidget(self.trades)
        self.results_box.hide()
        lay.addWidget(self.results_box)
        lay.addStretch()

    def on_show(self, arg=None):
        if isinstance(arg, dict) and arg.get("ticker"):
            self.picker.reload(keep=arg["ticker"])
            self.want_strategy = arg.get("strategy")
            self.calculate()
        else:
            self.picker.reload(keep=self.state.market)

    # ------------------------------------------------------------------ calculate
    def calculate(self):
        if self.job is not None:
            return
        tickers = self.picker.tickers()
        if not tickers:
            QMessageBox.information(self, "No markets", "You have not starred any markets yet. Choose another "
                                    "market, or star some on the Markets page.")
            return
        self.state.market = self.picker.current()
        start = self.date.date().toPython()
        p = self.state.prefs
        p.set("whatif_date", start.isoformat())
        p.set("whatif_money", self.money.value())
        p.set("whatif_share", self.share.value())
        what = (self.picker.currentText().replace("★ ", "").split("  ·  ")[0] if self.picker.is_group()
                else BY_TICKER[tickers[0]].name)
        self.params = (tickers, pd.Timestamp(start), self.money.value(), self.share.value() / 100.0, what)
        each = self.money.value() / len(tickers)
        self.btn.setEnabled(False)
        self.btn.setText("Calculating...")
        self.progress.setMaximum(0)
        self.progress.show()
        self.progress_msg.setText("Starting...")
        self.progress_msg.show()
        args = [(t, pd.Timestamp(start), each, self.share.value() / 100.0, self.state.token) for t in tickers]
        msg = ("Following every strategy on {done} of {total} markets..." if len(tickers) > 1
               else "Following every strategy, trade by trade...")
        self.job = ProcJob(engine.whatif_market, args, msg)
        self.job.progress.connect(self._progress)
        self.job.done.connect(self._done)
        self.job.failed.connect(self._failed)
        self.job.start()

    def _progress(self, msg, done, total):
        if total > 1:
            self.progress.setMaximum(total)
            self.progress.setValue(done)
        self.progress_msg.setText(msg)

    def _finish(self):
        self.job = None
        self.btn.setEnabled(True)
        self.btn.setText("Calculate")
        self.progress.hide()
        self.progress_msg.hide()

    def _failed(self, msg):
        self._finish()
        QMessageBox.warning(self, "Could not calculate", msg.split("\n\n")[0])

    def _done(self, out):
        self._finish()
        res = _combine_results(out, self.params[0], self.params[2])
        if not res:
            QMessageBox.information(self, "No prices yet", "There are no saved prices for this choice yet. Go to "
                                    "Home and press 'Update prices now', then try again.")
            return
        self.results = res
        QTimer.singleShot(0, self.fill_table)       # small steps, so the window keeps responding

    def fill_table(self):
        tickers, start, money0, share, what = self.params
        hold = self.results["buy_hold"]
        rows = sorted(STRATEGIES, key=lambda s: -self.results[s.key].final_money)
        items = []
        for s in rows:
            w = self.results[s.key]
            name = s.name + ("  (the yardstick)" if s.benchmark else "")
            if s.benchmark:
                cmp_txt, col = "", None
            else:
                diff = w.final_money - hold.final_money
                cmp_txt, col = f"{money(abs(diff))} {'better' if diff > 0 else 'worse'}", color_for(diff)
            items.append([cell(name, ACCENT if s.benchmark else None, data=s.key),
                          cell(money(w.final_money), numeric=True),
                          cell(money(w.profit, True), color_for(w.profit), numeric=True),
                          cell(f"{w.pct:+.1f}%", color_for(w.profit), numeric=True),
                          cell(f"{len(w.trades):,}", numeric=True), cell(f"{w.wins:,}", numeric=True),
                          cell(f"{w.losses:,}", numeric=True), cell(f"-{w.biggest_drop:.0f}%", numeric=True),
                          cell(cmp_txt, col, numeric=True)])
        fill_table(self.table, items)
        best = next(s for s in rows if not s.benchmark)
        bw = self.results[best.key]
        beat = sum(1 for s in STRATEGIES if not s.benchmark and self.results[s.key].final_money > hold.final_money)
        n_strat = sum(1 for s in STRATEGIES if not s.benchmark)
        first_day = min((w.curve.index[0] for w in self.results.values() if not w.curve.empty), default=start)
        self.result_title.setText(f"{money(money0)} on {what}, from {start:%d %B %Y}, "
                                  f"{share * 100:.0f}% of your money per trade")
        self.f_best.setText(money(bw.final_money))
        self.f_best.setStyleSheet(f"color: {color_for(bw.profit)};")
        self.f_best_sub.setText(f"{best.name}, {bw.pct:+.1f}%")
        self.f_hold.setText(money(hold.final_money))
        self.f_hold.setStyleSheet(f"color: {color_for(hold.profit)};")
        self.f_hold_sub.setText(f"{hold.pct:+.1f}%, the yardstick")
        self.f_beat.setText(f"{beat} of {n_strat}")
        self.f_beat_sub.setText("after trading costs")
        late = first_day.normalize() > start.normalize() + pd.Timedelta(days=7)
        self.late.setText(f"Prices for this choice only start on {first_day:%d %b %Y}, so the calculation starts "
                          "then." if late else "")
        self.late.setVisible(late)
        self.results_box.show()
        self.btn_xl.setEnabled(True)
        keys = [s.key for s in rows]
        want = self.want_strategy if self.want_strategy in keys else best.key
        self.want_strategy = None
        self.table.selectRow(keys.index(want))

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
        self.trades_title.setText(f"Every trade of {name} <span style='color:{MUTED}'>&nbsp;{len(w.trades):,}</span>")
        QTimer.singleShot(0, lambda: self.fill_trades(w) if self.selected_key() == key else None)

    # ------------------------------------------------------------------ chart + trades
    def draw_chart(self, name, w: WhatIf, hold: WhatIf | None):
        self.chart.removeAllSeries()
        for ax in self.chart.axes():
            self.chart.removeAxis(ax)
        self.chart_title.setText(f"Your money day by day: {name}")
        self.chart_sub.setText(
            f"<span style='color:{ACCENT}'>\u2014 {name}</span>&nbsp;&nbsp;&nbsp;"
            f"<span style='color:#9A9A94'>\u2014 Just buying and holding</span>" if hold else
            f"<span style='color:{ACCENT}'>\u2014 {name}</span>")
        x = QDateTimeAxis()
        x.setFormat("MMM yyyy")
        y = QValueAxis()
        y.setLabelFormat("$%.0f")
        for ax in (x, y):
            ax.setLabelsFont(mono_font(11))
            ax.setLabelsColor(QColor(MUTED))
            ax.setGridLineColor(QColor("#EEEEEB"))
            ax.setLinePen(QPen(QColor(RULE)))
        y.setTickCount(6)
        self.chart.addAxis(x, Qt.AlignBottom)
        self.chart.addAxis(y, Qt.AlignLeft)
        lo, hi = float("inf"), float("-inf")

        def series(curve):
            step = max(1, len(curve) // 1500)
            c = curve.iloc[::step]
            if c.index[-1] != curve.index[-1]:
                c = pd.concat([c, curve.iloc[-1:]])
            ser = QLineSeries()
            for ts, v in c.items():
                ser.append(QDateTime(ts.to_pydatetime()).toMSecsSinceEpoch(), float(v))
            return ser, c

        if hold is not None and not hold.curve.empty:
            ser, c = series(hold.curve)
            pen = QPen(QColor("#A3A39D"))
            pen.setWidthF(1.5)
            ser.setPen(pen)
            self.chart.addSeries(ser)
            ser.attachAxis(x)
            ser.attachAxis(y)
            lo, hi = min(lo, float(c.min())), max(hi, float(c.max()))
        if not w.curve.empty:
            ser, c = series(w.curve)
            lo, hi = min(lo, float(c.min())), max(hi, float(c.max()))
            line = ser
            pen = QPen(QColor(ACCENT))
            pen.setWidthF(2.5)
            line.setPen(pen)
            self.chart.addSeries(line)
            line.attachAxis(x)
            line.attachAxis(y)
        if lo < hi:
            pad = (hi - lo) * 0.05
            y.setRange(max(0.0, lo - pad), hi + pad)

    def fill_trades(self, w: WhatIf):
        rows = []
        for t in reversed(w.trades):
            rows.append([
                cell(t.market),
                cell(t.direction + (" (joined)" if t.joined else ""), GREEN if t.direction == "BUY" else RED),
                cell(f"{t.entry_date:%d %b %Y}", numeric=True),
                cell(_px(t.entry_price), numeric=True),
                cell(f"{t.exit_date:%d %b %Y}" if t.exit_date is not None else "still open", numeric=True),
                cell(_px(t.exit_price), numeric=True),
                cell(money(t.invested), numeric=True),
                cell(money(t.profit, True), color_for(t.profit), numeric=True),
                cell(f"{t.pct:+.2f}%", color_for(t.profit), numeric=True),
                cell(t.reason, INK2),
            ])
        fill_table(self.trades, rows)
        self.trades.setToolTip("'Joined' means the trade was already open on your start date; you join it at that "
                               "day's opening price. 'Still open' trades are valued at the latest closing price.")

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
    from openpyxl.utils import get_column_letter
    for i, wd in enumerate(widths, 1):
        ws.column_dimensions[get_column_letter(i)].width = wd
