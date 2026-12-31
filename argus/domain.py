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


@dataclass(frozen=True, slots=True)
class NewsItem:
    source: str
    title: str
    link: str
    summary: str
    published_at_ms: int
    fetched_at_ms: int

    def validate(self) -> None:
        if not self.source or not self.title:
            raise ValueError("Некорректная новость")

        if self.published_at_ms < 0 or self.fetched_at_ms < 0:
            raise ValueError("Некорректное время новости")


@dataclass(frozen=True, slots=True)
class CurrencyRate:
    base: str
    quote: str
    rate: Decimal
    source: str
    timestamp_ms: int

    def validate(self) -> None:
        if not self.base or not self.quote or not self.source:
            raise ValueError("Некорректная валютная пара")

        if not self.rate.is_finite() or self.rate <= 0:
            raise ValueError("Некорректный курс")

        if self.timestamp_ms < 0:
            raise ValueError("Некорректное время курса")


@dataclass(frozen=True, slots=True)
class MarketIndex:
    symbol: str
    name: str
    price: Decimal
    change_percent: float
    source: str
    as_of: str
    timestamp_ms: int

    def validate(self) -> None:
        if not self.symbol or not self.source:
            raise ValueError("Некорректный индекс")

        if not self.price.is_finite() or self.price <= 0:
            raise ValueError("Некорректная цена индекса")

        if self.timestamp_ms < 0:
            raise ValueError("Некорректное время индекса")
