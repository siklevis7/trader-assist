"""Trade with MetaTrader 5 (optional): the original MT5 tools, opened only when the user asks."""
from __future__ import annotations

import logging

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QMessageBox, QVBoxLayout, QWidget

from ..common import button, card_frame, heading_row, label, page_widget

log = logging.getLogger(__name__)


class MT5Page(QWidget):
    def __init__(self, state):
        super().__init__()
        self.state = state
        self.window = None
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(0, 0, 0, 0)
        self.intro, lay = page_widget()
        self.lay.addWidget(self.intro)
        lay.addLayout(heading_row("Trade with MetaTrader 5"))
        f, cl = card_frame(gap=12)
        f.setMaximumWidth(920)
        cl.addWidget(label(
            "<b>This page is optional. You do not need it.</b> Everything else in the app works without it: you can read the "
            "instructions on <b>What to do today</b> and place the trades yourself in the HFM app on your phone or "
            "computer."))
        cl.addWidget(label(
            "This page is for people who have installed <b>MetaTrader 5</b> (MT5), the trading program that HFM "
            "provides for Windows, and want extra tools that work with it:"))
        cl.addWidget(label(
            "<ul><li>Short-term (intraday) signals on 15-minute and 1-hour prices, with a one-click <b>Place trade</b> "
            "button. Nothing is ever placed without your click.</li>"
            "<li>Your open trades, with automatic break-even and trailing stop.</li>"
            "<li>A trade journal saved to Excel, a backtester and settings.</li></ul>"))
        cl.addWidget(label(
            "<b>Before you start:</b> install MT5 from the HFM website, open it and log in to your HFM account "
            "(start with a <b>demo</b> account). TraderAssist never asks for your password: it talks to the MT5 "
            "program that is already logged in.", "note"))
        cl.addWidget(label(
            "Our own tests found that the short-term signals did <b>not</b> make money reliably after costs. Treat "
            "them as an experiment, on a demo account.", "warn"))
        row = QHBoxLayout()
        b = button("Open the MetaTrader 5 tools", "bigButton")
        b.clicked.connect(self.open_tools)
        row.addWidget(b)
        row.addStretch()
        cl.addLayout(row)
        lay.addWidget(f)
        lay.addStretch()

    def on_show(self, arg=None):
        pass

    def open_tools(self):
        try:
            from ..main_window import MainWindow
            win = MainWindow(self.state.settings)
        except Exception as e:
            log.error("could not open the MT5 tools", exc_info=True)
            QMessageBox.warning(self, "MetaTrader 5", f"The MetaTrader 5 tools could not be opened:\n{e}")
            return
        win.setWindowFlags(Qt.Widget)
        self.intro.hide()
        self.lay.addWidget(win)
        win.show()
        self.window = win

    def can_close(self) -> bool:
        """Asks the embedded MT5 tools whether the app may quit (it warns about open trades)."""
        if self.window is None:
            return True
        return self.window.close()
