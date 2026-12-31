"""Общие структуры рыночных данных."""

from dataclasses import dataclass
from decimal import Decimal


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

    def validate(self) -> None:
        if not self.symbol or self.interval <= 0:
            raise ValueError("Некорректный инструмент или интервал")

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
