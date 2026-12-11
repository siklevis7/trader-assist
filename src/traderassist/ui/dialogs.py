"""Disclaimer, live-trading unlock and per-order confirmation dialogs."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QCheckBox, QDialog, QDialogButtonBox, QLabel, QLineEdit,
                               QMessageBox, QTextBrowser, QVBoxLayout)

from ..stats import fmt_pf
from .common import RED

DISCLAIMER = """
<h2>Before you use TraderAssist</h2>
<p><b>Trading forex, gold, indices and crypto CFDs with leverage is high-risk.</b> Most retail
traders lose money. You can lose more than you expect, quickly.</p>
<ul>
<li>TraderAssist is a tool, <b>not financial advice</b>. Its authors are not licensed advisers.</li>
<li>No software can guarantee profits. Past and backtested results do not predict future results.</li>
<li>Every trade is your decision: nothing is placed until you click <b>Place trade</b>.</li>
<li>Start in <b>Paper</b> mode or on a <b>demo account</b>. Only consider real money after weeks
of demo results you are happy with, and only money you can afford to lose.</li>
<li>Software and connections can fail. Stop-losses are always placed at the broker, but check
your MT5 terminal regularly.</li>
<li>TraderAssist never asks for or stores your broker password.</li>
</ul>
"""


class DisclaimerDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("TraderAssist - Risk warning")
        self.resize(620, 520)
        lay = QVBoxLayout(self)
        tb = QTextBrowser()
        tb.setHtml(DISCLAIMER)
        lay.addWidget(tb)
        self.chk = QCheckBox("I understand the risks and that I am responsible for my own trades.")
        lay.addWidget(self.chk)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText("Accept")
        bb.button(QDialogButtonBox.Ok).setEnabled(False)
        self.chk.toggled.connect(bb.button(QDialogButtonBox.Ok).setEnabled)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)


class LiveUnlockDialog(QDialog):
    """Shown before orders can be sent to a REAL-money account."""

    def __init__(self, demo_perf: dict, paper_perf: dict, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Switch to LIVE trading (real money)")
        self.resize(560, 480)
        lay = QVBoxLayout(self)

        def line(name, p):
            if not p or not p.get("trades"):
                return f"<li><b>{name}:</b> no closed trades yet</li>"
            return (f"<li><b>{name}:</b> {p['trades']} trades over {p.get('days', 0)} days, "
                    f"win rate {p['win_rate']:.0f}%, profit factor {fmt_pf(p['profit_factor'])}, "
                    f"average {p['avg_r']:+.2f}R, max drawdown {p['max_drawdown_pct']:.1f}%, "
                    f"net {p['net_profit']:+.2f}</li>")

        demo_n = (demo_perf or {}).get("trades", 0) + (paper_perf or {}).get("trades", 0)
        warn = ""
        if demo_n < 50:
            warn = (f"<p style='color:{RED}'><b>You have only {demo_n} practice trades.</b> "
                    "We recommend at least 50 trades over 4+ weeks with a profit factor above 1.3 "
                    "and drawdown under 10% before using real money.</p>")
        lab = QLabel(
            f"<h3 style='color:{RED}'>You are about to trade with REAL money</h3>"
            "<p>Your practice results so far:</p><ul>" + line("Demo account", demo_perf) +
            line("Paper trading", paper_perf) + "</ul>" + warn +
            "<p>In live mode TraderAssist uses the lower live risk setting and asks you to confirm "
            "every order again.</p><p>Type <b>LIVE</b> below to continue.</p>")
        lab.setWordWrap(True)
        lab.setTextFormat(Qt.RichText)
        lay.addWidget(lab)
        self.edit = QLineEdit()
        self.edit.setPlaceholderText("Type LIVE")
        lay.addWidget(self.edit)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        ok = bb.button(QDialogButtonBox.Ok)
        ok.setText("Enable live trading")
        ok.setEnabled(False)
        self.edit.textChanged.connect(lambda t: ok.setEnabled(t.strip() == "LIVE"))
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)


def confirm_live_order(parent, sig: dict) -> bool:
    msg = (f"REAL MONEY ORDER\n\n{sig['direction']} {sig['volume']} lots {sig['symbol']}\n"
           f"Entry ~{sig['entry']}\nStop-loss {sig['stop']}\nTake-profit {sig['target']}\n"
           f"Risk {sig['risk_money']:.2f} {sig['currency']} ({sig['risk_pct']:.2f}% of balance)\n\n"
           "Send this order to your live account?")
    r = QMessageBox.warning(parent, "Confirm live order", msg,
                            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
    return r == QMessageBox.Yes
