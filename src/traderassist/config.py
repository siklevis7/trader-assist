"""User settings, stored as JSON in the user's app-data folder."""
from __future__ import annotations

import json
import logging
import os
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

from . import APP_NAME

log = logging.getLogger(__name__)

# Candidate markets and the names brokers commonly use for them (suffixes are matched too).
DEFAULT_MARKETS: dict[str, list[str]] = {
    "EURUSD": ["EURUSD"],
    "GBPUSD": ["GBPUSD"],
    "USDJPY": ["USDJPY"],
    "XAUUSD": ["XAUUSD", "GOLD"],
    "US30": ["US30", "DJI30", "USA30", "WS30", "DJ30", "US30Cash"],
    "NAS100": ["NAS100", "USA100", "USTEC", "US100", "NDX100", "NQ100"],
    "GER40": ["GER40", "DE40", "GER30", "DAX40", "DE30", "GERMANY40"],
    "BTCUSD": ["BTCUSD", "BITCOIN"],
}

# Currencies whose high-impact news moves each market.
MARKET_CURRENCIES: dict[str, list[str]] = {
    "EURUSD": ["EUR", "USD"],
    "GBPUSD": ["GBP", "USD"],
    "USDJPY": ["USD", "JPY"],
    "XAUUSD": ["USD"],
    "US30": ["USD"],
    "NAS100": ["USD"],
    "GER40": ["EUR"],
    "BTCUSD": ["USD"],
}

# Which sessions each market is traded in.
MARKET_SESSIONS: dict[str, list[str]] = {
    "EURUSD": ["london", "newyork"],
    "GBPUSD": ["london", "newyork"],
    "USDJPY": ["london", "newyork"],
    "XAUUSD": ["london", "newyork"],
    "US30": ["newyork"],
    "NAS100": ["newyork"],
    "GER40": ["london"],
    "BTCUSD": ["london", "newyork"],
}


SETTINGS_VERSION = 2

# Default strategy configuration. NOT a proven edge: no strategy passed testing on HFM data
# (see strategies/library.py). The H1 breakout was the least bad (about break-even).
STRATEGY_DEFAULTS: dict = {
    "strategies": ["h1_trend_breakout"],
    "enabled_markets": ["NAS100", "XAUUSD", "US30"],
    "entry_timeframe": "H1",
    "bias_timeframe": "H4",
    "min_rr": 3.0,
    "partial_close_fraction": 0.0,
    "move_to_breakeven": False,
    "trailing_stop": False,
    "day_end_close": True,
    "min_score": 0.0,
    "signal_expiry_bars": 1,
}


def app_dir() -> Path:
    base = os.environ.get("APPDATA") or str(Path.home())
    p = Path(base) / APP_NAME
    p.mkdir(parents=True, exist_ok=True)
    return p


def documents_dir() -> Path:
    p = Path.home() / "Documents" / APP_NAME
    p.mkdir(parents=True, exist_ok=True)
    return p


@dataclass
class Settings:
    # Markets
    enabled_markets: list[str] = field(default_factory=lambda: list(STRATEGY_DEFAULTS["enabled_markets"]))
    symbol_overrides: dict[str, str] = field(default_factory=dict)   # market -> broker symbol
    strategies: list[str] = field(default_factory=lambda: list(STRATEGY_DEFAULTS["strategies"]))
    entry_timeframe: str = "H1"
    bias_timeframe: str = "H4"
    settings_version: int = 0

    # Risk
    risk_pct_demo: float = 1.0
    risk_pct_live: float = 0.5
    daily_loss_limit_pct: float = 3.0
    max_trades_per_day: int = 6
    max_open_positions: int = 3
    max_open_risk_pct: float = 2.0
    losing_streak_reduce_after: int = 3   # halve risk after this many consecutive losses
    min_rr: float = 3.0
    max_spread_to_stop: float = 0.15      # skip if spread > 15% of stop distance
    correlation_threshold: float = 0.75

    # Trade management (defaults: fixed 3R target, day-end close; SL and TP sit at the broker)
    partial_close_fraction: float = 0.0   # fraction closed at 1R (0 = off)
    move_to_breakeven: bool = False
    trailing_stop: bool = False
    trail_after_r: float = 1.5
    trail_atr_mult: float = 1.5
    day_end_close: bool = True
    day_end_time_ny: str = "16:45"        # New York time; all app trades closed after this

    # Signals
    min_score: float = 0.0                # the default strategy was tested taking every signal
    news_filter: bool = True
    news_before_min: int = 30
    news_after_min: int = 30
    signal_expiry_bars: int = 1

    # Costs used in backtests
    commission_per_lot: float = 0.0       # round-turn, account currency
    slippage_points: float = 0.0

    # Mode
    paper_mode: bool = True               # simulate orders; nothing sent to broker
    live_unlocked: bool = False           # user typed LIVE and accepted warnings
    disclaimer_accepted: bool = False
    journal_path: str = ""

    def __post_init__(self):
        if self.settings_version == 0:
            self.settings_version = SETTINGS_VERSION

    def risk_pct(self, live: bool) -> float:
        return self.risk_pct_live if live else self.risk_pct_demo

    def validate(self) -> list[str]:
        """Clamp unsafe values; returns a list of corrections made."""
        fixes: list[str] = []

        def clamp(name: str, lo: float, hi: float) -> None:
            v = getattr(self, name)
            nv = min(max(v, lo), hi)
            if nv != v:
                setattr(self, name, type(v)(nv))
                fixes.append(f"{name} {v} -> {nv}")

        clamp("risk_pct_demo", 0.1, 3.0)
        clamp("risk_pct_live", 0.1, 2.0)
        clamp("daily_loss_limit_pct", 0.5, 10.0)
        clamp("max_trades_per_day", 1, 30)
        clamp("max_open_positions", 1, 10)
        clamp("max_open_risk_pct", 0.5, 10.0)
        clamp("min_rr", 1.0, 5.0)
        clamp("partial_close_fraction", 0.0, 0.9)
        clamp("min_score", 0.0, 100.0)
        clamp("max_spread_to_stop", 0.02, 0.5)
        order = ["M5", "M15", "M30", "H1", "H4"]
        if self.entry_timeframe not in order[:4]:
            fixes.append(f"entry_timeframe {self.entry_timeframe} -> H1")
            self.entry_timeframe = "H1"
        if self.bias_timeframe not in ("H1", "H4") or \
                order.index(self.bias_timeframe) <= order.index(self.entry_timeframe):
            new = "H4" if self.entry_timeframe == "H1" else "H1"
            fixes.append(f"bias_timeframe {self.bias_timeframe} -> {new}")
            self.bias_timeframe = new
        self.enabled_markets = [m for m in self.enabled_markets if m in DEFAULT_MARKETS]
        from .strategies.library import ALL_STRATEGIES
        self.strategies = [x for x in self.strategies if x in ALL_STRATEGIES] or \
            list(STRATEGY_DEFAULTS["strategies"])
        return fixes

    def apply_strategy_defaults(self) -> None:
        """Switch strategy-related settings to the current defaults."""
        for k, v in STRATEGY_DEFAULTS.items():
            setattr(self, k, list(v) if isinstance(v, list) else v)
        self.settings_version = SETTINGS_VERSION

    def journal_file(self) -> Path:
        if self.journal_path:
            return Path(self.journal_path)
        return documents_dir() / "TraderAssist_Journal.xlsx"


def settings_path() -> Path:
    return app_dir() / "settings.json"


def load_settings(path: Path | None = None) -> Settings:
    path = path or settings_path()
    s = Settings()
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            s.settings_version = 0   # files written before versioning carry no version
            known = {f.name for f in fields(Settings)}
            for k, v in data.items():
                if k in known:
                    setattr(s, k, v)
        except (json.JSONDecodeError, OSError, TypeError) as e:
            log.warning("Could not read settings (%s); using defaults", e)
    if s.settings_version < SETTINGS_VERSION:
        # Earlier versions defaulted to M15 strategies that lost clearly in testing.
        s.apply_strategy_defaults()
        log.info("Settings upgraded to the current default strategy configuration")
    for fix in s.validate():
        log.info("Setting corrected: %s", fix)
    return s


def save_settings(s: Settings, path: Path | None = None) -> None:
    path = path or settings_path()
    s.validate()
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(asdict(s), indent=2), encoding="utf-8")
    os.replace(tmp, path)
