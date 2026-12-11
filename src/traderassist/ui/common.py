"""Shared look, helpers and building blocks for the app's pages.

The look: a quiet ledger. Off-white paper, black ink, thin rules between rows, figures in a monospaced
face so columns line up. One accent colour (deep teal) marks the selected page and the main button;
green and red only ever mean profit and loss (or BUY and SELL).
"""
from __future__ import annotations

import json
import logging
import traceback
from pathlib import Path

from PySide6.QtCore import QObject, QThread, Qt, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QCompleter, QFrame, QHBoxLayout, QHeaderView, QLabel,
                               QMessageBox, QPushButton, QSizePolicy, QTableWidget, QTableWidgetItem, QTextBrowser,
                               QToolButton, QVBoxLayout, QWidget)

from ..config import app_dir
from ..daily.markets import MARKETS, POPULAR, Market

log = logging.getLogger(__name__)

# ----------------------------------------------------------------------------- palette
INK = "#171717"          # primary text
INK2 = "#525252"         # secondary text
MUTED = "#6B6B6B"        # meta, captions
PAGE = "#F7F7F5"         # page background (paper)
CARD = "#FFFFFF"
RAISED = "#EFEFEC"       # sidebar, inputs' hover, quiet boxes
RULE = "#E4E4E0"         # hairlines
RULE2 = "#D6D6D1"        # control borders
ACCENT = "#0F6B63"       # deep teal: selection + main button
ACCENT_DARK = "#0B524C"
ACCENT_SOFT = "#E3EFED"
GREEN, RED, AMBER = "#157F3D", "#B42318", "#8A4B0F"
GREY = MUTED
BLUE = ACCENT            # kept for older imports
TONE_COLORS = {"buy": GREEN, "sell": RED, "close": INK, "hold": INK2, "wait": MUTED}

SANS = "IBM Plex Sans"
MONO = "IBM Plex Mono"

STYLE = f"""
QWidget {{ font-family: "{SANS}"; font-size: 14px; color: {INK}; }}
QMainWindow, #page, #content {{ background: {PAGE}; }}
QToolTip {{ font-size: 13px; color: {INK}; background: {CARD}; border: 1px solid {RULE2}; padding: 6px 8px; }}

/* sidebar */
#sidebar {{ background: {RAISED}; border-right: 1px solid {RULE}; }}
#brand {{ font-size: 17px; font-weight: 600; padding: 0 12px; }}
#brandMeta {{ font-family: "{MONO}"; font-size: 12px; color: {MUTED}; padding: 0 12px; }}
#navSection {{ font-size: 12px; color: {MUTED}; padding: 0 12px; }}
#sidebar QPushButton {{ color: {INK2}; background: transparent; border: 1px solid transparent; text-align: left;
    padding: 0 12px; min-height: 36px; max-height: 36px; border-radius: 8px; }}
#sidebar QPushButton:hover {{ background: #E6E6E2; color: {INK}; }}
#sidebar QPushButton:checked {{ background: {CARD}; color: {ACCENT}; border: 1px solid {RULE}; font-weight: 500; }}
#sideStatus {{ font-size: 12px; color: {INK2}; padding: 0 12px; }}
#sideNote {{ font-size: 12px; color: {MUTED}; padding: 0 12px; }}
#backLink {{ background: transparent; border: none; color: {INK2}; padding: 0; text-align: left; font-size: 13px; }}
#backLink:hover {{ color: {ACCENT}; }}

/* type */
#h1 {{ font-size: 26px; font-weight: 500; }}
#h2 {{ font-size: 17px; font-weight: 500; }}
#h3 {{ font-size: 14px; font-weight: 500; }}
#lead {{ font-size: 15px; color: {INK2}; }}
#muted {{ color: {MUTED}; font-size: 13px; }}
#secondary {{ color: {INK2}; }}
#figLabel {{ color: {MUTED}; font-size: 12px; }}
#fig {{ font-family: "{MONO}"; font-size: 15px; }}
#figBig {{ font-family: "{MONO}"; font-size: 28px; }}

/* surfaces */
#card {{ background: {CARD}; border: 1px solid {RULE}; border-radius: 12px; }}
#note {{ background: {RAISED}; border-radius: 8px; padding: 12px 16px; color: {INK2}; }}
#warn {{ background: #F8F0E3; border-radius: 8px; padding: 12px 16px; color: #5C3A10; }}
#rule {{ background: {RULE}; max-height: 1px; min-height: 1px; border: none; }}

/* buttons */
QPushButton {{ font-size: 14px; }}
#bigButton {{ background: {ACCENT}; color: white; font-weight: 500; padding: 0 20px; min-height: 40px;
    border-radius: 8px; border: none; }}
#bigButton:hover {{ background: {ACCENT_DARK}; }}
#bigButton:disabled {{ background: #9DBDB8; }}
#plainButton {{ background: {CARD}; border: 1px solid {RULE2}; padding: 0 16px; min-height: 36px; border-radius: 8px;
    color: {INK}; }}
#plainButton:hover {{ background: {RAISED}; }}
#plainButton:disabled {{ color: #A3A3A3; }}
#linkButton {{ background: transparent; border: none; color: {ACCENT}; padding: 0; font-size: 13px; text-align: left; }}
#linkButton:hover {{ color: {ACCENT_DARK}; text-decoration: underline; }}
#segment {{ background: {CARD}; border: 1px solid {RULE2}; padding: 0 16px; min-height: 34px; color: {INK2}; }}
#segment:checked {{ background: {INK}; color: white; border-color: {INK}; }}
#segment:hover:!checked {{ background: {RAISED}; }}
#help {{ background: transparent; border: 1px solid {RULE2}; border-radius: 10px; color: {MUTED}; font-size: 12px;
    min-width: 20px; max-width: 20px; min-height: 20px; max-height: 20px; }}
#help:hover {{ border-color: {ACCENT}; color: {ACCENT}; }}
#navRow {{ background: {CARD}; border: 1px solid {RULE}; border-radius: 8px; text-align: left; padding: 12px 16px; }}
#navRow:hover {{ border-color: {RULE2}; background: #FCFCFB; }}

/* inputs */
QComboBox, QDateEdit, QDoubleSpinBox, QSpinBox, QLineEdit {{ padding: 0 10px; border: 1px solid {RULE2};
    border-radius: 8px; background: {CARD}; min-height: 34px; selection-background-color: {ACCENT_SOFT};
    selection-color: {INK}; }}
QComboBox:focus, QDateEdit:focus, QDoubleSpinBox:focus, QSpinBox:focus, QLineEdit:focus {{ border-color: {ACCENT}; }}
QComboBox::drop-down, QDateEdit::drop-down {{ border: none; width: 24px; }}
QComboBox QAbstractItemView {{ border: 1px solid {RULE2}; background: {CARD}; selection-background-color: {ACCENT_SOFT};
    selection-color: {INK}; outline: none; }}
QAbstractSpinBox::up-button, QAbstractSpinBox::down-button {{ width: 22px; border: none; }}
QCheckBox {{ spacing: 8px; color: {INK2}; }}

/* tables and lists */
QTableWidget, QTableView {{ background: {CARD}; border: 1px solid {RULE}; border-radius: 12px; gridline-color: {RULE};
    selection-background-color: {ACCENT_SOFT}; selection-color: {INK}; outline: none; }}
QTableWidget::item, QTableView::item {{ padding: 0 8px; border-bottom: 1px solid #EFEFEC; }}
QTableWidget::item:selected {{ background: {ACCENT_SOFT}; color: {INK}; }}
QHeaderView {{ background: transparent; }}
QHeaderView::section {{ background: {CARD}; color: {MUTED}; padding: 0 8px; min-height: 36px; border: none;
    border-bottom: 1px solid {RULE}; font-size: 12px; font-weight: 500; }}
QListWidget {{ background: {CARD}; border: 1px solid {RULE}; border-radius: 12px; padding: 4px; outline: none; }}
QListWidget::item {{ padding: 0 12px; min-height: 36px; border-radius: 8px; color: {INK2}; }}
QListWidget::item:hover {{ background: {RAISED}; }}
QListWidget::item:selected {{ background: {ACCENT_SOFT}; color: {INK}; }}
QTextBrowser {{ background: {CARD}; border: 1px solid {RULE}; border-radius: 12px; padding: 8px 12px; }}

/* progress + scrolling */
QProgressBar {{ border: none; border-radius: 3px; background: #E4E4E0; max-height: 6px; min-height: 6px; }}
QProgressBar::chunk {{ background: {ACCENT}; border-radius: 3px; }}
QScrollArea {{ border: none; background: transparent; }}
QScrollBar:vertical {{ background: transparent; width: 12px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: #CFCFCA; border-radius: 4px; min-height: 32px; }}
QScrollBar::handle:vertical:hover {{ background: #B5B5AF; }}
QScrollBar:horizontal {{ background: transparent; height: 12px; margin: 2px; }}
QScrollBar::handle:horizontal {{ background: #CFCFCA; border-radius: 4px; min-width: 32px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
QStatusBar {{ background: {PAGE}; }}
"""

# CSS for long texts (help, strategy pages, welcome screen)
RICH_CSS = f"""
body {{ font-family: "{SANS}"; font-size: 14px; color: {INK}; line-height: 150%; }}
h1 {{ font-size: 26px; font-weight: 500; margin: 4px 0 12px 0; }}
h2 {{ font-size: 19px; font-weight: 500; margin: 24px 0 8px 0; }}
h3 {{ font-size: 15px; font-weight: 500; margin: 20px 0 6px 0; }}
p, li, dd {{ color: #2E2E2E; }}
dt {{ font-weight: 600; margin-top: 10px; }}
dd {{ margin-left: 0; margin-bottom: 6px; }}
a {{ color: {ACCENT}; text-decoration: none; }}
.muted {{ color: {MUTED}; }}
.buy {{ color: {GREEN}; font-weight: 600; }}
.sell {{ color: {RED}; font-weight: 600; }}
.close {{ color: {INK}; font-weight: 600; }}
.keep {{ color: {INK2}; font-weight: 600; }}
.good {{ color: {GREEN}; font-weight: 600; }}
.maybe {{ color: {AMBER}; font-weight: 600; }}
.bad {{ color: {RED}; font-weight: 600; }}
code {{ font-family: "{MONO}"; }}
"""


def load_fonts() -> bool:
    """Loads IBM Plex (shipped with the app) so every computer shows the same letters."""
    from PySide6.QtGui import QFontDatabase
    folder = Path(__file__).resolve().parent / "fonts"
    ok = 0
    for f in sorted(folder.glob("*.ttf")):
        if QFontDatabase.addApplicationFont(str(f)) >= 0:
            ok += 1
    if not ok:
        log.warning("could not load the app fonts from %s; using the system font", folder)
    return ok > 0


def apply_light_theme(app) -> None:
    """Always use the light look, even when Windows is set to dark mode (keeps every page readable)."""
    from PySide6.QtGui import QColor, QPalette
    app.setStyle("Fusion")
    if load_fonts():
        f = QFont(SANS)
        f.setPixelSize(14)
        app.setFont(f)
    pal = QPalette()
    for role, col in ((QPalette.Window, PAGE), (QPalette.WindowText, INK), (QPalette.Base, CARD),
                      (QPalette.AlternateBase, "#FAFAF8"), (QPalette.Text, INK), (QPalette.Button, CARD),
                      (QPalette.ButtonText, INK), (QPalette.ToolTipBase, CARD), (QPalette.ToolTipText, INK),
                      (QPalette.Highlight, ACCENT), (QPalette.HighlightedText, "#FFFFFF"),
                      (QPalette.PlaceholderText, "#8F8F8A"), (QPalette.Link, ACCENT)):
        pal.setColor(role, QColor(col))
    pal.setColor(QPalette.Disabled, QPalette.Text, QColor("#A3A3A3"))
    pal.setColor(QPalette.Disabled, QPalette.ButtonText, QColor("#A3A3A3"))
    app.setPalette(pal)


def mono_font(px: int = 14, weight: int = 400) -> QFont:
    f = QFont(MONO)
    f.setPixelSize(px)
    f.setWeight(QFont.Weight(weight))
    return f


def money(v: float, signed: bool = False) -> str:
    s = f"${abs(v):,.2f}"
    if signed:
        return ("+" if v > 0 else "-" if v < 0 else "") + s
    return ("-" if v < 0 else "") + s


def pct(v: float) -> str:
    return f"{v:+.1f}%"


def color_for(v: float) -> str:
    return GREEN if v > 0 else RED if v < 0 else MUTED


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


def rule() -> QFrame:
    f = QFrame()
    f.setObjectName("rule")
    return f


def rich_browser(html_text: str = "") -> QTextBrowser:
    tb = QTextBrowser()
    tb.setOpenExternalLinks(True)
    tb.document().setDefaultStyleSheet(RICH_CSS)
    tb.document().setDocumentMargin(12)
    if html_text:
        tb.setHtml(html_text)
    return tb


def help_button(title: str, text: str, parent: QWidget | None = None) -> QToolButton:
    """A small round (?) button that explains something in plain words."""
    b = QToolButton(parent)
    b.setText("?")
    b.setObjectName("help")
    b.setToolTip("What does this mean? Click for an explanation")
    b.setCursor(Qt.PointingHandCursor)
    b.clicked.connect(lambda: explain(b, title, text))
    return b


def explain(parent, title: str, text: str) -> None:
    box = QMessageBox(parent)
    box.setWindowTitle(title)
    box.setTextFormat(Qt.RichText)
    box.setText(f"<style>{RICH_CSS}</style><h3>{title}</h3>{text}")
    box.setStandardButtons(QMessageBox.Ok)
    box.exec()


def card_frame(pad: int = 20, gap: int = 8) -> tuple[QFrame, QVBoxLayout]:
    f = QFrame()
    f.setObjectName("card")
    lay = QVBoxLayout(f)
    lay.setContentsMargins(pad, pad, pad, pad)
    lay.setSpacing(gap)
    return f, lay


def heading_row(title: str, help_title: str | None = None, help_text: str | None = None) -> QHBoxLayout:
    row = QHBoxLayout()
    row.setSpacing(12)
    row.addWidget(label(title, "h1", wrap=False))
    if help_text:
        row.addWidget(help_button(help_title or title, help_text), 0, Qt.AlignVCenter)
    row.addStretch()
    return row


def fast_table(cols: list[str], numeric: set[int] = frozenset(), min_height: int = 0) -> QTableWidget:
    """A read-only table that stays fast with thousands of rows (see fill_table)."""
    t = QTableWidget(0, len(cols))
    t.setHorizontalHeaderLabels(cols)
    t.verticalHeader().hide()
    t.verticalHeader().setDefaultSectionSize(34)
    t.setEditTriggers(QAbstractItemView.NoEditTriggers)
    t.setSelectionBehavior(QAbstractItemView.SelectRows)
    t.setSelectionMode(QAbstractItemView.SingleSelection)
    t.setShowGrid(False)
    t.setWordWrap(False)
    t.setFocusPolicy(Qt.StrongFocus)
    t.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
    t.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
    hh = t.horizontalHeader()
    hh.setHighlightSections(False)
    hh.setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
    hh.setSectionResizeMode(QHeaderView.Interactive)
    hh.setStretchLastSection(True)
    hh.setResizeContentsPrecision(150)       # measure 150 rows, not all of them
    for c in numeric:
        it = t.horizontalHeaderItem(c)
        it.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
    if min_height:
        t.setMinimumHeight(min_height)
    t._numeric = set(numeric)
    return t


def cell(text: str, color: str | None = None, numeric: bool = False, sort=None, data=None) -> QTableWidgetItem:
    it = QTableWidgetItem(text)
    it.setTextAlignment((Qt.AlignRight if numeric else Qt.AlignLeft) | Qt.AlignVCenter)
    if numeric:
        it.setFont(mono_font(13))
    if color:
        from PySide6.QtGui import QColor
        it.setForeground(QColor(color))
    if data is not None:
        it.setData(Qt.UserRole, data)
    return it


def fill_table(t: QTableWidget, rows: list[list[QTableWidgetItem]]) -> None:
    """Fills a table in one go. Resizing columns once at the end (not after every cell) keeps it instant."""
    t.setUpdatesEnabled(False)
    t.setSortingEnabled(False)
    t.clearContents()
    t.setRowCount(len(rows))
    for r, items in enumerate(rows):
        for c, it in enumerate(items):
            if it is not None:
                t.setItem(r, c, it)
    t.resizeColumnsToContents()
    for c in range(t.columnCount() - 1):
        t.setColumnWidth(c, min(t.columnWidth(c) + 16, 420))
    t.setUpdatesEnabled(True)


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
            hfm = f"  ·  {m.hfm}" if m.hfm else ""
            self.addItem(f"{star}{m.name}{hfm}  ·  {m.kind}", m.ticker)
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
    lay.setContentsMargins(40, 32, 40, 40)
    lay.setSpacing(16)
    return w, lay


def market_of(ticker: str) -> Market | None:
    from ..daily.markets import BY_TICKER
    return BY_TICKER.get(ticker)
