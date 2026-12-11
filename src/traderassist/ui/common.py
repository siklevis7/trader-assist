"""Shared look, helpers and building blocks for the app's pages."""
from __future__ import annotations

import json
import logging
import traceback

from PySide6.QtCore import QObject, QThread, Qt, Signal
from PySide6.QtWidgets import (QComboBox, QCompleter, QFrame, QHBoxLayout, QLabel, QMessageBox,
                               QPushButton, QSizePolicy, QToolButton, QVBoxLayout, QWidget)

from ..config import app_dir
from ..daily.markets import MARKETS, POPULAR, Market

log = logging.getLogger(__name__)

GREEN, RED, BLUE, AMBER, GREY = "#1B7F3B", "#B3261E", "#1F6FEB", "#9A6700", "#5D6B7A"
TONE_COLORS = {"buy": GREEN, "sell": RED, "close": AMBER, "hold": BLUE, "wait": GREY}

STYLE = """
QWidget { font-family: "Segoe UI"; font-size: 11pt; color: #16202C; }
QMainWindow, #page { background: #F6F7F9; }
#sidebar { background: #16202C; }
#sidebar QPushButton { color: #E6EBF1; background: transparent; border: none; text-align: left;
    padding: 12px 18px; font-size: 12pt; border-radius: 8px; margin: 2px 8px; }
#sidebar QPushButton:hover { background: #263240; }
#sidebar QPushButton:checked { background: #1F6FEB; color: white; font-weight: bold; }
#appTitle { color: white; font-size: 16pt; font-weight: bold; padding: 18px 18px 4px 18px; }
#appSub { color: #93A1B0; font-size: 9pt; padding: 0 18px 14px 18px; }
#h1 { font-size: 20pt; font-weight: bold; }
#h2 { font-size: 14pt; font-weight: bold; }
#muted { color: #5D6B7A; }
#card { background: white; border: 1px solid #DFE4EA; border-radius: 10px; }
#bigButton { background: #1F6FEB; color: white; font-size: 12pt; font-weight: bold; padding: 10px 22px;
    border-radius: 8px; border: none; }
#bigButton:disabled { background: #9DB7E0; }
#plainButton { background: white; border: 1px solid #C9D1DC; padding: 8px 16px; border-radius: 8px; }
#plainButton:hover { background: #EEF1F5; }
#help { background: #EEF1F5; border: 1px solid #C9D1DC; border-radius: 12px; font-weight: bold;
    min-width: 24px; max-width: 24px; min-height: 24px; max-height: 24px; color: #1F6FEB; }
#note { background: #EEF4FF; border-left: 4px solid #1F6FEB; padding: 10px 12px; border-radius: 6px; }
#warn { background: #FFF4E5; border-left: 4px solid #9A6700; padding: 10px 12px; border-radius: 6px; }
QTableWidget { background: white; border: 1px solid #DFE4EA; border-radius: 8px; gridline-color: #EEF1F5; }
QHeaderView::section { background: #EEF1F5; padding: 6px; border: none; font-weight: bold; }
QComboBox, QDateEdit, QDoubleSpinBox, QSpinBox, QLineEdit { padding: 6px 8px; border: 1px solid #C9D1DC;
    border-radius: 6px; background: white; min-height: 22px; }
QProgressBar { border: 1px solid #C9D1DC; border-radius: 6px; text-align: center; background: white; height: 18px; }
QProgressBar::chunk { background: #1F6FEB; border-radius: 5px; }
QScrollArea { border: none; background: transparent; }
QListWidget { background: white; border: 1px solid #DFE4EA; border-radius: 8px; padding: 4px; }
QListWidget::item { padding: 9px 8px; border-radius: 6px; }
QListWidget::item:selected { background: #1F6FEB; color: white; }
QToolTip { font-size: 10pt; }
QAbstractSpinBox::up-button, QAbstractSpinBox::down-button { width: 24px; }
"""


def apply_light_theme(app) -> None:
    """Always use the light look, even when Windows is set to dark mode (keeps every page readable)."""
    from PySide6.QtGui import QColor, QPalette
    app.setStyle("Fusion")
    pal = QPalette()
    for role, col in ((QPalette.Window, "#F6F7F9"), (QPalette.WindowText, "#16202C"), (QPalette.Base, "#FFFFFF"),
                      (QPalette.AlternateBase, "#F3F5F8"), (QPalette.Text, "#16202C"), (QPalette.Button, "#FFFFFF"),
                      (QPalette.ButtonText, "#16202C"), (QPalette.ToolTipBase, "#FFFFE8"),
                      (QPalette.ToolTipText, "#16202C"), (QPalette.Highlight, "#1F6FEB"),
                      (QPalette.HighlightedText, "#FFFFFF"), (QPalette.PlaceholderText, "#8A96A3"),
                      (QPalette.Link, "#1F6FEB")):
        pal.setColor(role, QColor(col))
    pal.setColor(QPalette.Disabled, QPalette.Text, QColor("#9AA5B1"))
    pal.setColor(QPalette.Disabled, QPalette.ButtonText, QColor("#9AA5B1"))
    app.setPalette(pal)


def money(v: float, signed: bool = False) -> str:
    s = f"${abs(v):,.2f}"
    if signed:
        return ("+" if v > 0 else "-" if v < 0 else "") + s
    return ("-" if v < 0 else "") + s


def pct(v: float) -> str:
    return f"{v:+.1f}%"


def color_for(v: float) -> str:
    return GREEN if v > 0 else RED if v < 0 else GREY


def label(text: str, name: str | None = None, wrap: bool = True, rich: bool = True) -> QLabel:
    lb = QLabel(text)
    if name:
        lb.setObjectName(name)
    lb.setWordWrap(wrap)
    if rich:
        lb.setTextFormat(Qt.RichText)
        lb.setOpenExternalLinks(True)
    lb.setTextInteractionFlags(Qt.TextSelectableByMouse | Qt.LinksAccessibleByMouse)
    return lb


def help_button(title: str, text: str, parent: QWidget | None = None) -> QToolButton:
    """A round (?) button that explains something in plain words."""
    b = QToolButton(parent)
    b.setText("?")
    b.setObjectName("help")
    b.setToolTip("Click for an explanation")
    b.setCursor(Qt.PointingHandCursor)
    b.clicked.connect(lambda: explain(b, title, text))
    return b


def explain(parent, title: str, text: str) -> None:
    box = QMessageBox(parent)
    box.setWindowTitle(title)
    box.setTextFormat(Qt.RichText)
    box.setText(f"<h3>{title}</h3>{text}")
    box.setStandardButtons(QMessageBox.Ok)
    box.exec()


def card_frame() -> tuple[QFrame, QVBoxLayout]:
    f = QFrame()
    f.setObjectName("card")
    lay = QVBoxLayout(f)
    lay.setContentsMargins(16, 14, 16, 14)
    lay.setSpacing(6)
    return f, lay


def heading_row(title: str, help_title: str | None = None, help_text: str | None = None) -> QHBoxLayout:
    row = QHBoxLayout()
    row.addWidget(label(title, "h1", wrap=False))
    if help_text:
        row.addWidget(help_button(help_title or title, help_text))
    row.addStretch()
    return row


# ----------------------------------------------------------------------------- preferences
class Prefs:
    """Small per-user choices (my markets, calculator defaults), saved as JSON."""

    def __init__(self):
        self.path = app_dir() / "app_prefs.json"
        try:
            self.d = json.loads(self.path.read_text(encoding="utf-8"))
        except Exception:
            self.d = {}

    def get(self, k, default=None):
        return self.d.get(k, default)

    def set(self, k, v):
        self.d[k] = v
        try:
            self.path.write_text(json.dumps(self.d, indent=1), encoding="utf-8")
        except Exception as e:
            log.warning("could not save preferences: %s", e)

    @property
    def my_markets(self) -> list[str]:
        return list(self.d.get("my_markets", []))


# ----------------------------------------------------------------------------- market picker
ALL_POPULAR = "__popular__"
ALL_MINE = "__mine__"


class MarketPicker(QComboBox):
    """A searchable list of markets: type part of a name (e.g. 'gold', 'apple', 'eur')."""

    def __init__(self, prefs: Prefs, allow_groups: bool = True, parent=None):
        super().__init__(parent)
        self.prefs = prefs
        self.allow_groups = allow_groups
        self.setEditable(True)
        self.setInsertPolicy(QComboBox.NoInsert)
        self.setMinimumWidth(330)
        self.setMaxVisibleItems(18)
        self.reload()
        comp = self.completer()
        comp.setFilterMode(Qt.MatchContains)
        comp.setCompletionMode(QCompleter.PopupCompletion)
        comp.setCaseSensitivity(Qt.CaseInsensitive)

    def reload(self, keep: str | None = None):
        keep = keep or self.current()
        self.blockSignals(True)
        self.clear()
        if self.allow_groups:
            self.addItem(f"All popular markets ({len(POPULAR)})", ALL_POPULAR)
            if self.prefs.my_markets:
                self.addItem(f"My markets ({len(self.prefs.my_markets)})", ALL_MINE)
        mine = set(self.prefs.my_markets)
        for m in sorted(MARKETS, key=lambda m: (m.ticker not in mine, not m.popular, MARKETS.index(m))):
            star = "★ " if m.ticker in mine else ""
            hfm = f"  -  HFM: {m.hfm}" if m.hfm else ""
            self.addItem(f"{star}{m.name}  ({m.kind}){hfm}", m.ticker)
        i = self.findData(keep) if keep else -1
        self.setCurrentIndex(i if i >= 0 else (self.findData("GC=F")))
        self.blockSignals(False)

    def current(self) -> str | None:
        i = self.currentIndex()
        return self.itemData(i) if i >= 0 else None

    def tickers(self) -> list[str]:
        cur = self.current()
        if cur == ALL_POPULAR:
            return list(POPULAR)
        if cur == ALL_MINE:
            return self.prefs.my_markets
        return [cur] if cur else []

    def is_group(self) -> bool:
        return self.current() in (ALL_POPULAR, ALL_MINE)


# ----------------------------------------------------------------------------- background jobs
class _Runner(QObject):
    progress = Signal(str, int, int)
    done = Signal(object)
    failed = Signal(str)

    def __init__(self, fn, args, kwargs):
        super().__init__()
        self.fn, self.args, self.kwargs = fn, args, kwargs

    def run(self):
        try:
            kwargs = dict(self.kwargs)
            if kwargs.pop("_progress", False):
                kwargs["progress"] = self.progress.emit
            self.done.emit(self.fn(*self.args, **kwargs))
        except Exception as e:
            log.error("background job failed", exc_info=True)
            self.failed.emit(f"{e}\n\n{traceback.format_exc(limit=3)}")


class Job(QObject):
    """Runs fn in a background thread so the window never freezes.

    with_progress=True passes progress=callable(message, done, total) to fn.
    """
    progress = Signal(str, int, int)
    done = Signal(object)
    failed = Signal(str)

    _alive: set = set()

    def __init__(self, fn, *args, with_progress: bool = False, **kwargs):
        super().__init__()
        if with_progress:
            kwargs["_progress"] = True
        self.thread = QThread()
        self.runner = _Runner(fn, args, kwargs)
        self.runner.moveToThread(self.thread)
        self.thread.started.connect(self.runner.run)
        self.runner.progress.connect(self.progress)
        self.runner.done.connect(self._finish_ok)
        self.runner.failed.connect(self._finish_err)

    def start(self) -> "Job":
        Job._alive.add(self)
        self.thread.start()
        return self

    def _finish_ok(self, res):
        self._stop()
        self.done.emit(res)

    def _finish_err(self, msg):
        self._stop()
        self.failed.emit(msg)

    def _stop(self):
        self.thread.quit()
        self.thread.wait(5000)
        Job._alive.discard(self)

    @classmethod
    def stop_all(cls, wait_ms: int = 8000) -> None:
        """Called when the app closes: let running background work finish (or stop it) so nothing crashes."""
        for job in list(cls._alive):
            job.thread.quit()
            if not job.thread.wait(wait_ms):
                job.thread.terminate()
                job.thread.wait(2000)
            cls._alive.discard(job)


def button(text: str, kind: str = "plainButton") -> QPushButton:
    b = QPushButton(text)
    b.setObjectName(kind)
    b.setCursor(Qt.PointingHandCursor)
    b.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
    return b


def page_widget() -> tuple[QWidget, QVBoxLayout]:
    w = QWidget()
    w.setObjectName("page")
    lay = QVBoxLayout(w)
    lay.setContentsMargins(28, 22, 28, 22)
    lay.setSpacing(12)
    return w, lay


def market_of(ticker: str) -> Market | None:
    from ..daily.markets import BY_TICKER
    return BY_TICKER.get(ticker)
