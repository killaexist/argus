"""Общие структуры рыночных данных."""

from dataclasses import dataclass
from decimal import Decimal


MARKET_CATEGORIES = ("spot", "linear")


@dataclass(frozen=True, slots=True)
class Candle:
    symbol: str
    interval: int
    timestamp_ms: int
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: Decimal
    turnover: Decimal
    category: str = "spot"

    def validate(self) -> None:
        if not self.symbol or self.interval <= 0:
            raise ValueError("Некорректный инструмент или интервал")

        if self.category not in MARKET_CATEGORIES:
            raise ValueError("Некорректная категория рынка")

        if self.timestamp_ms < 0:
            raise ValueError("Некорректное время свечи")

        prices = (self.open, self.high, self.low, self.close)

        if any(not p.is_finite() or p <= 0 for p in prices):
            raise ValueError("Цена должна быть положительной")

        if self.high < max(self.open, self.close, self.low):
            raise ValueError("Некорректный максимум свечи")

        if self.low > min(self.open, self.close, self.high):
            raise ValueError("Некорректный минимум свечи")

        for value in (self.volume, self.turnover):
            if not value.is_finite() or value < 0:
                raise ValueError("Некорректный торговый объём")


@dataclass(frozen=True, slots=True)
class FundingRate:
    symbol: str
    timestamp_ms: int
    rate: Decimal

    def validate(self) -> None:
        if not self.symbol or self.timestamp_ms < 0:
            raise ValueError("Некорректная запись funding")

        if not self.rate.is_finite() or abs(self.rate) >= 1:
            raise ValueError("Некорректная ставка funding")


@dataclass(frozen=True, slots=True)
class OpenInterest:
    symbol: str
    interval: str
    timestamp_ms: int
    value: Decimal

    def validate(self) -> None:
        if not self.symbol or not self.interval or self.timestamp_ms < 0:
            raise ValueError("Некорректная запись открытого интереса")

        if not self.value.is_finite() or self.value < 0:
            raise ValueError("Некорректный открытый интерес")
