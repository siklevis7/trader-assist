"""Core data types shared across the app."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum


class Direction(str, Enum):
    BUY = "BUY"
    SELL = "SELL"

    @property
    def sign(self) -> int:
        return 1 if self is Direction.BUY else -1

    @property
    def opposite(self) -> "Direction":
        return Direction.SELL if self is Direction.BUY else Direction.BUY


class AccountKind(str, Enum):
    DEMO = "DEMO"
    LIVE = "LIVE"
    PAPER = "PAPER"   # simulated orders on real MT5 prices; nothing is sent to the broker


@dataclass(frozen=True)
class SymbolSpec:
    """Contract details needed for sizing and validating orders."""
    name: str
    digits: int
    point: float
    tick_size: float
    tick_value: float          # account-currency value of one tick move for 1.0 lot
    volume_min: float
    volume_max: float
    volume_step: float
    stops_level: int = 0       # minimum SL/TP distance from price, in points
    freeze_level: int = 0
    contract_size: float = 1.0
    trade_allowed: bool = True
    currency_base: str = ""
    currency_profit: str = ""

    def round_price(self, price: float) -> float:
        ticks = round(price / self.tick_size)
        return round(ticks * self.tick_size, self.digits)


@dataclass
class AccountInfo:
    login: int
    kind: AccountKind
    currency: str
    balance: float
    equity: float
    margin_free: float
    leverage: int
    server: str = ""
    company: str = ""


@dataclass
class Quote:
    symbol: str
    bid: float
    ask: float
    time: datetime

    @property
    def spread(self) -> float:
        return self.ask - self.bid


@dataclass
class Setup:
    """A trade idea produced by a strategy, before sizing."""
    symbol: str
    strategy: str
    direction: Direction
    entry: float
    stop: float
    target: float                    # final take-profit (>= min R:R)
    bar_time: datetime
    reasons: list[str] = field(default_factory=list)
    confluence: dict[str, float] = field(default_factory=dict)  # factor -> points earned
    features: dict[str, float] = field(default_factory=dict)
    score: float = 0.0               # 0-100 final score
    model_prob: float | None = None
    warnings: list[str] = field(default_factory=list)

    @property
    def risk_distance(self) -> float:
        return abs(self.entry - self.stop)

    @property
    def rr(self) -> float:
        d = self.risk_distance
        return abs(self.target - self.entry) / d if d > 0 else 0.0

    @property
    def tp1(self) -> float:
        """Partial-profit level at 1R."""
        return self.entry + self.direction.sign * self.risk_distance

    @property
    def key(self) -> str:
        return f"{self.symbol}|{self.strategy}|{self.direction.value}|{self.bar_time.isoformat()}"


@dataclass
class OrderPlan:
    """A sized, validated order ready to send."""
    setup: Setup
    volume: float
    entry: float
    stop: float
    target: float
    risk_money: float
    risk_pct: float
    account_kind: AccountKind


@dataclass
class Position:
    ticket: int
    symbol: str
    direction: Direction
    volume: float
    open_price: float
    sl: float
    tp: float
    open_time: datetime
    profit: float = 0.0
    comment: str = ""
    magic: int = 0
