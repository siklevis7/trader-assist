"""High-impact economic news filter.

Uses the free weekly calendar feed published by Forex Factory (no account or personal data is
sent). If the feed can't be reached, signals show a warning instead of silently trading blind.
"""
from __future__ import annotations

import json
import logging
import time
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

from ..config import MARKET_CURRENCIES

log = logging.getLogger(__name__)

FEED_URL = "https://nfs.faireconomy.media/ff_calendar_thisweek.json"
REFRESH_SECONDS = 3 * 3600


@dataclass
class NewsEvent:
    time: datetime
    currency: str
    impact: str
    title: str


class NewsCalendar:
    def __init__(self, cache_file: Path, enabled: bool = True):
        self.cache_file = Path(cache_file)
        self.enabled = enabled
        self.events: list[NewsEvent] = []
        self.last_fetch = 0.0
        self.status = "not loaded"
        self._load_cache()

    def _parse(self, raw: list[dict]) -> list[NewsEvent]:
        out = []
        for e in raw:
            try:
                if e.get("impact") != "High":
                    continue
                t = datetime.fromisoformat(e["date"]).astimezone(timezone.utc)
                out.append(NewsEvent(t, e.get("country", ""), e["impact"], e.get("title", "")))
            except (KeyError, ValueError):
                continue
        return out

    def _load_cache(self) -> None:
        if self.cache_file.exists():
            try:
                data = json.loads(self.cache_file.read_text(encoding="utf-8"))
                self.events = self._parse(data["events"])
                self.last_fetch = data.get("fetched", 0)
                self.status = "cached"
            except (OSError, json.JSONDecodeError, KeyError):
                pass

    def refresh(self, force: bool = False) -> None:
        if not self.enabled:
            self.status = "disabled"
            return
        if not force and time.time() - self.last_fetch < REFRESH_SECONDS and self.events:
            return
        try:
            req = urllib.request.Request(FEED_URL, headers={"User-Agent": "TraderAssist/0.1"})
            with urllib.request.urlopen(req, timeout=15) as r:
                raw = json.loads(r.read().decode("utf-8"))
            self.events = self._parse(raw)
            self.last_fetch = time.time()
            self.cache_file.write_text(json.dumps({"fetched": self.last_fetch, "events": raw}),
                                       encoding="utf-8")
            self.status = f"ok ({len(self.events)} high-impact events this week)"
        except Exception as e:  # network problems must not crash the app
            log.warning("News calendar fetch failed: %s", e)
            stale = time.time() - self.last_fetch > 7 * 86400
            self.status = "unavailable" if stale or not self.events else "using cached copy"
            if stale:
                self.events = []

    @property
    def reliable(self) -> bool:
        return self.enabled and bool(self.events) and time.time() - self.last_fetch < 7 * 86400

    def blocking_event(self, market: str, when: datetime, before_min: int, after_min: int) -> NewsEvent | None:
        if not self.enabled:
            return None
        cur = set(MARKET_CURRENCIES.get(market, []))
        for e in self.events:
            if e.currency in cur and \
                    e.time - timedelta(minutes=before_min) <= when <= e.time + timedelta(minutes=after_min):
                return e
        return None

    def upcoming(self, market: str, when: datetime, hours: int = 8) -> list[NewsEvent]:
        cur = set(MARKET_CURRENCIES.get(market, []))
        return [e for e in self.events
                if e.currency in cur and when <= e.time <= when + timedelta(hours=hours)]
