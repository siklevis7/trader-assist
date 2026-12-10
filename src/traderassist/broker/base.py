"""Broker interface. Every component talks to this, never to MetaTrader5 directly."""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime

import pandas as pd

from ..models import AccountInfo, Direction, Position, Quote, SymbolSpec


class BrokerError(Exception):
    """Raised when the broker refuses or fails an operation. The message is user-readable."""


@dataclass
class ClosedDeal:
    """An exit (full or partial) of a position, as recorded by the broker."""
    position_ticket: int
    symbol: str
    volume: float
    price: float
    time: datetime
    profit: float
    commission: float
    swap: float
    reason: str   # "SL", "TP", "MANUAL", "APP", "STOPOUT", "OTHER"


class PriceSource(ABC):
    @abstractmethod
    def symbol_spec(self, symbol: str) -> SymbolSpec: ...

    @abstractmethod
    def quote(self, symbol: str) -> Quote: ...

    @abstractmethod
    def rates(self, symbol: str, timeframe: str, count: int) -> pd.DataFrame: ...

    @abstractmethod
    def rates_range(self, symbol: str, timeframe: str, start: datetime, end: datetime) -> pd.DataFrame: ...

    @abstractmethod
    def resolve_symbol(self, market: str, aliases: list[str], override: str = "") -> str | None: ...

    def loss_per_lot(self, symbol: str, direction: Direction, entry: float, stop: float) -> float:
        """Money lost on 1.0 lot if price goes from entry to stop (positive number)."""
        spec = self.symbol_spec(symbol)
        ticks = abs(entry - stop) / spec.tick_size
        return ticks * spec.tick_value


class Broker(PriceSource):
    @abstractmethod
    def account(self) -> AccountInfo: ...

    @abstractmethod
    def positions(self, magic: int | None = None) -> list[Position]: ...

    @abstractmethod
    def margin_required(self, symbol: str, direction: Direction, volume: float, price: float) -> float: ...

    @abstractmethod
    def open(self, symbol: str, direction: Direction, volume: float, sl: float, tp: float,
             magic: int, comment: str) -> tuple[int, float]:
        """Open a market position. Returns (position ticket, fill price)."""

    @abstractmethod
    def modify(self, ticket: int, sl: float, tp: float) -> None: ...

    @abstractmethod
    def close(self, ticket: int, volume: float | None = None) -> float:
        """Close all or part of a position. Returns the fill price."""

    @abstractmethod
    def closed_deals(self, since: datetime) -> list[ClosedDeal]: ...
