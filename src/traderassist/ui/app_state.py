"""Shared state of the app: saved prices, the all-markets summary, preferences and page switching."""
from __future__ import annotations

import logging
from datetime import datetime

import pandas as pd
from PySide6.QtCore import QObject, Signal

from ..daily import data, engine
from .common import MUTED, Job, Prefs

log = logging.getLogger(__name__)

AUTO_UPDATE_HOURS = 3.0


def _refresh_work(force: bool, progress) -> dict:
    changed = False
    if force or data.needs_update(AUTO_UPDATE_HOURS):
        st = data.update(progress=progress)
        changed = bool(st.get("ok"))
        if not st.get("ok") and not data.read_status().get("updated"):
            raise RuntimeError("Could not download any prices. Please check that this computer is connected "
                               "to the internet, then press 'Update prices now'.")
    summary = engine.load_summary()
    if summary is None:
        summary = engine.summarize_all(progress=progress)
        changed = True
    return {"summary": summary, "changed": changed}


class AppState(QObject):
    busy = Signal(str, int, int)        # message, done, total
    idle = Signal(str)                  # final message
    summary_changed = Signal()
    go = Signal(str, object)            # page key, optional argument

    def __init__(self, settings):
        super().__init__()
        self.settings = settings
        self.prefs = Prefs()
        self.summary: dict | None = engine.load_summary()
        self.job: Job | None = None
        self.last_error = ""

    # ------------------------------------------------------------------ info
    @property
    def markets(self) -> dict:
        return (self.summary or {}).get("markets", {})

    @property
    def reports(self) -> dict:
        """The scorecard for each period (worked out once per price update, in the background)."""
        return (self.summary or {}).get("reports", {})

    @property
    def token(self):
        """Changes whenever prices are updated; helper processes use it to forget old results."""
        return data.read_status().get("updated")

    # one market choice shared by 'What to do today' and 'What if...'
    @property
    def market(self) -> str:
        return self.prefs.get("market", "GC=F")

    @market.setter
    def market(self, ticker: str) -> None:
        if ticker and ticker != self.prefs.get("market"):
            self.prefs.set("market", ticker)

    def short_status(self) -> str:
        st = data.read_status()
        if not st.get("updated"):
            return "Prices not downloaded yet"
        ts = datetime.fromisoformat(st["updated"]).astimezone()
        nd = self.newest_day()
        day = f"Prices up to {nd:%a %d %b}" if nd is not None else "Prices downloaded"
        return f"{day}<br><span style='color:{MUTED}'>checked {self._ago(ts)}</span>"

    @staticmethod
    def _ago(ts) -> str:
        mins = int((datetime.now().astimezone() - ts).total_seconds() // 60)
        return ("just now" if mins < 2 else f"{mins} minutes ago" if mins < 90 else
                f"{mins // 60} hours ago" if mins < 48 * 60 else f"{mins // 1440} days ago")

    def updated_text(self) -> str:
        st = data.read_status()
        if not st.get("updated"):
            return "Prices have not been downloaded yet."
        ts = datetime.fromisoformat(st["updated"]).astimezone()      # in this computer's time zone
        return f"Prices last downloaded on {ts:%A %d %B %Y at %H:%M} ({self._ago(ts)})."

    def newest_day(self) -> pd.Timestamp | None:
        lasts = [m["last"] for m in self.markets.values() if m.get("last") is not None]
        return max(lasts) if lasts else None

    @property
    def is_busy(self) -> bool:
        return self.job is not None

    # ------------------------------------------------------------------ refresh
    def refresh(self, force: bool = False) -> bool:
        """Download new prices if needed (or if forced) and rebuild the summary, in the background."""
        if self.job is not None:
            return False
        if not force and self.summary is not None and not data.needs_update(AUTO_UPDATE_HOURS):
            return False
        self.busy.emit("Starting...", 0, 0)
        self.job = Job(_refresh_work, force, with_progress=True)
        self.job.progress.connect(self.busy)
        self.job.done.connect(self._done)
        self.job.failed.connect(self._failed)
        self.job.start()
        return True

    def _done(self, res):
        self.job = None
        self.last_error = ""
        if res["changed"]:
            engine.clear_cache()
        self.summary = res["summary"]
        self.summary_changed.emit()
        self.idle.emit("Everything is up to date.")

    def _failed(self, msg):
        self.job = None
        self.last_error = msg.split("\n\n")[0]
        log.warning("refresh failed: %s", msg)
        self.idle.emit("Could not update: " + self.last_error)
