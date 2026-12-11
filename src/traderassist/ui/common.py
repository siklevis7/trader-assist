"""Shared look, helpers and building blocks for the app's pages.

The look: a quiet ledger. Off-white paper, black ink, thin rules between rows, figures in a monospaced
face so columns line up. One accent colour (deep teal) marks the selected page and the main button;
green and red only ever mean profit and loss (or BUY and SELL).
"""
from __future__ import annotations

import json
import logging
import os
import traceback
from pathlib import Path

from PySide6.QtCore import QObject, QPoint, QRect, QSize, QThread, Qt, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QCompleter, QFrame, QHBoxLayout, QHeaderView, QLabel,
                               QLayout,
                               QMessageBox, QPushButton, QSizePolicy, QTableWidget, QTableWidgetItem, QTextBrowser,
                               QToolButton, QVBoxLayout, QWidget)

from ..config import app_dir
from ..daily.markets import MARKETS, POPULAR, Market

log = logging.getLogger(__name__)

# ----------------------------------------------------------------------------- palette
# Two looks with the same roles: light (paper and ink) and dark (graphite). The look is chosen when the app
# starts: the user's choice in the menu, or else the same as Windows.
LIGHT = dict(
    INK="#171717", INK2="#525252", MUTED="#6B6B6B", PAGE="#F7F7F5", CARD="#FFFFFF", RAISED="#EFEFEC",
    RULE="#E4E4E0", RULE2="#D6D6D1", ACCENT="#0F6B63", ACCENT_FILL="#0F6B63", ACCENT_DARK="#0B524C",
    ACCENT_SOFT="#E3EFED", GREEN="#157F3D", RED="#B42318", AMBER="#8A4B0F", ON_INK="#FFFFFF", ON_COLOR="#FFFFFF",
    SIDE_HOVER="#E6E6E2", ROW_RULE="#EFEFEC", NAV_HOVER="#FCFCFB", WARN_BG="#F8F0E3", WARN_INK="#5C3A10",
    FILL_DISABLED="#9DBDB8", TEXT_DISABLED="#A3A3A3", PLACEHOLDER="#8F8F8A", SCROLL="#B4B4AE",
    SCROLL_HOVER="#8A8A84", BODY="#2E2E2E", CHART_GRID="#EEEEEB", CHART_HOLD="#A3A39D", BAR_QUIET="#C8C8C2",
    ALT_BASE="#FAFAF8",
)
DARK_COLORS = dict(
    INK="#E8E8E6", INK2="#B8B8B4", MUTED="#8F8F8B", PAGE="#141414", CARD="#202020", RAISED="#1A1A1A",
    RULE="#2E2E2E", RULE2="#424242", ACCENT="#5CC2B4", ACCENT_FILL="#13796F", ACCENT_DARK="#0F655D",
    ACCENT_SOFT="#1D3B37", GREEN="#4CC27A", RED="#F2766B", AMBER="#E3A857", ON_INK="#141414", ON_COLOR="#101010",
    SIDE_HOVER="#262626", ROW_RULE="#292929", NAV_HOVER="#262626", WARN_BG="#2A2318", WARN_INK="#EBCB98",
    FILL_DISABLED="#2C4A46", TEXT_DISABLED="#666666", PLACEHOLDER="#7C7C78", SCROLL="#505050",
    SCROLL_HOVER="#727272", BODY="#D9D9D6", CHART_GRID="#2B2B2B", CHART_HOLD="#7E7E79", BAR_QUIET="#4A4A47",
    ALT_BASE="#1D1D1D",
)


def windows_uses_dark() -> bool:
    """True when Windows is set to dark mode for apps."""
    try:
        import winreg
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                             r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize")
        return winreg.QueryValueEx(key, "AppsUseLightTheme")[0] == 0
    except Exception:
        return False


def theme_choice() -> str:
    """'system' (same as Windows), 'light' or 'dark', from the saved preferences."""
    env = os.environ.get("TRADERASSIST_THEME")
    if env in ("system", "light", "dark"):
        return env
    try:
        v = json.loads((app_dir() / "app_prefs.json").read_text(encoding="utf-8")).get("theme", "system")
        return v if v in ("system", "light", "dark") else "system"
    except Exception:
        return "system"


THEME = theme_choice()
DARK = THEME == "dark" or (THEME == "system" and windows_uses_dark())
C = DARK_COLORS if DARK else LIGHT
INK, INK2, MUTED, PAGE, CARD, RAISED = C["INK"], C["INK2"], C["MUTED"], C["PAGE"], C["CARD"], C["RAISED"]
RULE, RULE2 = C["RULE"], C["RULE2"]
ACCENT, ACCENT_FILL, ACCENT_DARK, ACCENT_SOFT = C["ACCENT"], C["ACCENT_FILL"], C["ACCENT_DARK"], C["ACCENT_SOFT"]
GREEN, RED, AMBER = C["GREEN"], C["RED"], C["AMBER"]
ON_INK, ON_COLOR = C["ON_INK"], C["ON_COLOR"]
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
#sidebar QPushButton:hover {{ background: {C["SIDE_HOVER"]}; color: {INK}; }}
#sidebar QPushButton:checked {{ background: {CARD}; color: {ACCENT}; border: 1px solid {RULE}; font-weight: 500; }}
#sideStatus {{ font-size: 12px; color: {INK2}; padding: 0 12px; }}
#sideNote {{ font-size: 12px; color: {MUTED}; padding: 0 12px; }}
#sideScroll {{ background: {RAISED}; border: none; border-right: 1px solid {RULE}; }}
#sidebar {{ border-right: none; }}
#themeLink {{ background: transparent; border: none; color: {INK2}; padding: 0 12px; text-align: left; font-size: 12px;
    min-height: 24px; }}
#themeLink:hover {{ color: {ACCENT}; text-decoration: underline; }}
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
#warn {{ background: {C["WARN_BG"]}; border-radius: 8px; padding: 12px 16px; color: {C["WARN_INK"]}; }}
#rule {{ background: {RULE}; max-height: 1px; min-height: 1px; border: none; }}

/* buttons */
QPushButton {{ font-size: 14px; }}
#bigButton {{ background: {ACCENT_FILL}; color: white; font-weight: 500; padding: 0 20px; min-height: 40px;
    border-radius: 8px; border: none; }}
#bigButton:hover {{ background: {ACCENT_DARK}; }}
#bigButton:disabled {{ background: {C["FILL_DISABLED"]}; color: {C["TEXT_DISABLED"]}; }}
#plainButton {{ background: {CARD}; border: 1px solid {RULE2}; padding: 0 16px; min-height: 36px; border-radius: 8px;
    color: {INK}; }}
#plainButton:hover {{ background: {RAISED}; }}
#plainButton:disabled {{ color: {C["TEXT_DISABLED"]}; }}
#linkButton {{ background: transparent; border: none; color: {ACCENT}; padding: 0; font-size: 13px; text-align: left; }}
#linkButton:hover {{ color: {ACCENT}; text-decoration: underline; }}
#segment {{ background: {CARD}; border: 1px solid {RULE2}; padding: 0 16px; min-height: 34px; color: {INK2}; }}
#segment:checked {{ background: {INK}; color: {ON_INK}; border-color: {INK}; }}
#segment:hover:!checked {{ background: {RAISED}; }}
#help {{ background: transparent; border: 1px solid {RULE2}; border-radius: 10px; color: {MUTED}; font-size: 12px;
    min-width: 20px; max-width: 20px; min-height: 20px; max-height: 20px; }}
#help:hover {{ border-color: {ACCENT}; color: {ACCENT}; }}
#navRow {{ background: {CARD}; border: 1px solid {RULE}; border-radius: 8px; text-align: left; padding: 12px 16px; }}
#navRow:hover {{ border-color: {RULE2}; background: {C["NAV_HOVER"]}; }}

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
QTableWidget::item, QTableView::item {{ padding: 0 8px; border-bottom: 1px solid {C["ROW_RULE"]}; }}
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
QProgressBar {{ border: none; border-radius: 3px; background: {RULE}; max-height: 6px; min-height: 6px; }}
QProgressBar::chunk {{ background: {ACCENT}; border-radius: 3px; }}
QScrollArea {{ border: none; background: transparent; }}
QScrollBar:vertical {{ background: {RAISED}; width: 14px; margin: 0; border-left: 1px solid {RULE}; }}
QScrollBar::handle:vertical {{ background: {C["SCROLL"]}; border-radius: 4px; min-height: 40px; margin: 2px 3px; }}
QScrollBar::handle:vertical:hover, QScrollBar::handle:vertical:pressed {{ background: {C["SCROLL_HOVER"]}; }}
QScrollBar:horizontal {{ background: {RAISED}; height: 14px; margin: 0; border-top: 1px solid {RULE}; }}
QScrollBar::handle:horizontal {{ background: {C["SCROLL"]}; border-radius: 4px; min-width: 40px; margin: 3px 2px; }}
QScrollBar::handle:horizontal:hover, QScrollBar::handle:horizontal:pressed {{ background: {C["SCROLL_HOVER"]}; }}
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
p, li, dd {{ color: {C["BODY"]}; }}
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


def apply_theme(app) -> None:
    """Applies the chosen look (light or dark) and the app's font to the whole app."""
    from PySide6.QtGui import QColor, QPalette
    app.setStyle("Fusion")
    if load_fonts():
        f = QFont(SANS)
        f.setPixelSize(14)
        app.setFont(f)
    pal = QPalette()
    for role, col in ((QPalette.Window, PAGE), (QPalette.WindowText, INK), (QPalette.Base, CARD),
                      (QPalette.AlternateBase, C["ALT_BASE"]), (QPalette.Text, INK), (QPalette.Button, CARD),
                      (QPalette.ButtonText, INK), (QPalette.ToolTipBase, CARD), (QPalette.ToolTipText, INK),
                      (QPalette.Highlight, ACCENT_FILL), (QPalette.HighlightedText, "#FFFFFF"),
                      (QPalette.PlaceholderText, C["PLACEHOLDER"]), (QPalette.Link, ACCENT),
                      (QPalette.BrightText, RED), (QPalette.Light, CARD), (QPalette.Midlight, RAISED),
                      (QPalette.Mid, RULE2), (QPalette.Dark, RULE2), (QPalette.Shadow, "#000000")):
        pal.setColor(role, QColor(col))
    for role in (QPalette.Text, QPalette.ButtonText, QPalette.WindowText):
        pal.setColor(QPalette.Disabled, role, QColor(C["TEXT_DISABLED"]))
    app.setPalette(pal)
    app.setStyleSheet(STYLE)


apply_light_theme = apply_theme      # older name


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
    lay.setContentsMargins(32, 24, 32, 32)
    lay.setSpacing(16)
    return w, lay


def market_of(ticker: str) -> Market | None:
    from ..daily.markets import BY_TICKER
    return BY_TICKER.get(ticker)


class FlowLayout(QLayout):
    """Lays items out in a row and wraps them onto the next line when the window is narrow
    (so nothing is ever cut off or needs sideways scrolling)."""

    def __init__(self, parent=None, hspacing: int = 24, vspacing: int = 12):
        super().__init__(parent)
        self._items = []
        self._h, self._v = hspacing, vspacing
        self.setContentsMargins(0, 0, 0, 0)

    def addItem(self, item):
        self._items.append(item)

    def count(self):
        return len(self._items)

    def itemAt(self, i):
        return self._items[i] if 0 <= i < len(self._items) else None

    def takeAt(self, i):
        return self._items.pop(i) if 0 <= i < len(self._items) else None

    def expandingDirections(self):
        return Qt.Orientations(0)

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        return self._do_layout(QRect(0, 0, width, 0), True)

    def setGeometry(self, rect):
        super().setGeometry(rect)
        self._do_layout(rect, False)

    def sizeHint(self):
        w = h = 0
        for it in self._items:
            s = it.sizeHint()
            w += s.width() + self._h
            h = max(h, s.height())
        m = self.contentsMargins()
        return QSize(w + m.left() + m.right(), h + m.top() + m.bottom())

    def minimumSize(self):
        size = QSize()
        for it in self._items:
            size = size.expandedTo(it.minimumSize())
        m = self.contentsMargins()
        return size + QSize(m.left() + m.right(), m.top() + m.bottom())

    def _do_layout(self, rect, test_only):
        m = self.contentsMargins()
        r = rect.adjusted(m.left(), m.top(), -m.right(), -m.bottom())
        x, y, line_h = r.x(), r.y(), 0
        for it in self._items:
            if it.isEmpty():
                continue
            s = it.sizeHint()
            if it.widget() is not None and it.widget().hasHeightForWidth():
                s = QSize(min(s.width(), r.width()), it.widget().heightForWidth(min(s.width(), r.width())))
            if x + s.width() > r.right() + 1 and line_h > 0:
                x, y, line_h = r.x(), y + line_h + self._v, 0
            if not test_only:
                it.setGeometry(QRect(QPoint(x, y), s))
            x += s.width() + self._h
            line_h = max(line_h, s.height())
        return y + line_h - rect.y() + m.bottom()


def flow_widget(widgets, hspacing: int = 24, vspacing: int = 12) -> QWidget:
    w = QWidget()
    fl = FlowLayout(w, hspacing, vspacing)
    for x in widgets:
        fl.addWidget(x)
    return w


def field_block(title: str, widget: QWidget, hint: str = "", width: int = 220) -> QWidget:
    """A form field: a small title above the box, an optional hint below; a fixed width so rows can wrap."""
    w = QWidget()
    lay = QVBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(4)
    t = QLabel(title)
    t.setObjectName("figLabel")
    lay.addWidget(t)
    widget.setMinimumWidth(0)
    lay.addWidget(widget)
    if hint:
        h = QLabel(hint)
        h.setObjectName("muted")
        lay.addWidget(h)
    w.setFixedWidth(width)
    return w


def figure_block(title: str, value: str, color: str | None = None) -> QWidget:
    """A label above a monospaced figure (price, stop loss...), as on an order slip."""
    w = QWidget()
    lay = QVBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(2)
    t = QLabel(title)
    t.setObjectName("figLabel")
    v = QLabel(value)
    v.setObjectName("fig")
    v.setTextInteractionFlags(Qt.TextSelectableByMouse)
    if color:
        v.setStyleSheet(f"color: {color};")
    lay.addWidget(t)
    lay.addWidget(v)
    return w
