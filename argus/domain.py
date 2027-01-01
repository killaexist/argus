"""Общие структуры рыночных данных."""

from dataclasses import dataclass
from decimal import Decimal


MARKET_CATEGORIES = ("spot", "linear")


def _validate_times(item) -> None:
    for name in (
        "occurred_at_ms",
        "published_at_ms",
        "received_at_ms",
        "available_at_ms",
    ):
        if getattr(item, name) < 0:
            raise ValueError(f"Некорректная метка времени: {name}")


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
    occurred_at_ms: int = -1
    published_at_ms: int = -1
    received_at_ms: int = -1
    available_at_ms: int = -1

    def __post_init__(self) -> None:
        published = self.timestamp_ms + self.interval * 60_000

        for name, fallback in (
            ("occurred_at_ms", self.timestamp_ms),
            ("published_at_ms", published),
            ("received_at_ms", published),
            ("available_at_ms", published),
        ):
            if getattr(self, name) < 0:
                object.__setattr__(self, name, fallback)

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

        for stamp in (
            self.occurred_at_ms,
            self.published_at_ms,
            self.received_at_ms,
            self.available_at_ms,
        ):
            if stamp < 0:
                raise ValueError("Некорректная метка времени свечи")


@dataclass(frozen=True, slots=True)
class FundingRate:
    symbol: str
    timestamp_ms: int
    rate: Decimal
    occurred_at_ms: int = -1
    published_at_ms: int = -1
    received_at_ms: int = -1
    available_at_ms: int = -1

    def __post_init__(self) -> None:
        for name in (
            "occurred_at_ms",
            "published_at_ms",
            "received_at_ms",
            "available_at_ms",
        ):
            if getattr(self, name) < 0:
                object.__setattr__(self, name, self.timestamp_ms)

    def validate(self) -> None:
        if not self.symbol or self.timestamp_ms < 0:
            raise ValueError("Некорректная запись funding")

        if not self.rate.is_finite() or abs(self.rate) >= 1:
            raise ValueError("Некорректная ставка funding")

        _validate_times(self)


@dataclass(frozen=True, slots=True)
class OpenInterest:
    symbol: str
    interval: str
    timestamp_ms: int
    value: Decimal
    occurred_at_ms: int = -1
    published_at_ms: int = -1
    received_at_ms: int = -1
    available_at_ms: int = -1

    def __post_init__(self) -> None:
        for name in (
            "occurred_at_ms",
            "published_at_ms",
            "received_at_ms",
            "available_at_ms",
        ):
            if getattr(self, name) < 0:
                object.__setattr__(self, name, self.timestamp_ms)

    def validate(self) -> None:
        if not self.symbol or not self.interval or self.timestamp_ms < 0:
            raise ValueError("Некорректная запись открытого интереса")

        if not self.value.is_finite() or self.value < 0:
            raise ValueError("Некорректный открытый интерес")

        _validate_times(self)


@dataclass(frozen=True, slots=True)
class NewsItem:
    source: str
    title: str
    link: str
    summary: str
    published_at_ms: int
    fetched_at_ms: int
    occurred_at_ms: int = -1
    received_at_ms: int = -1
    available_at_ms: int = -1

    def __post_init__(self) -> None:
        for name, fallback in (
            ("occurred_at_ms", self.published_at_ms),
            ("received_at_ms", self.fetched_at_ms),
            ("available_at_ms", self.fetched_at_ms),
        ):
            if getattr(self, name) < 0:
                object.__setattr__(self, name, fallback)

    def validate(self) -> None:
        if not self.source or not self.title:
            raise ValueError("Некорректная новость")

        if self.published_at_ms < 0 or self.fetched_at_ms < 0:
            raise ValueError("Некорректное время новости")

        _validate_times(self)


@dataclass(frozen=True, slots=True)
class CurrencyRate:
    base: str
    quote: str
    rate: Decimal
    source: str
    timestamp_ms: int
    occurred_at_ms: int = -1
    published_at_ms: int = -1
    received_at_ms: int = -1
    available_at_ms: int = -1

    def __post_init__(self) -> None:
        for name in (
            "occurred_at_ms",
            "published_at_ms",
            "received_at_ms",
            "available_at_ms",
        ):
            if getattr(self, name) < 0:
                object.__setattr__(self, name, self.timestamp_ms)

    def validate(self) -> None:
        if not self.base or not self.quote or not self.source:
            raise ValueError("Некорректная валютная пара")

        if not self.rate.is_finite() or self.rate <= 0:
            raise ValueError("Некорректный курс")

        if self.timestamp_ms < 0:
            raise ValueError("Некорректное время курса")

        _validate_times(self)


@dataclass(frozen=True, slots=True)
class MarketIndex:
    symbol: str
    name: str
    price: Decimal
    change_percent: float
    source: str
    as_of: str
    timestamp_ms: int
    occurred_at_ms: int = -1
    published_at_ms: int = -1
    received_at_ms: int = -1
    available_at_ms: int = -1

    def __post_init__(self) -> None:
        for name in (
            "occurred_at_ms",
            "published_at_ms",
            "received_at_ms",
            "available_at_ms",
        ):
            if getattr(self, name) < 0:
                object.__setattr__(self, name, self.timestamp_ms)

    def validate(self) -> None:
        if not self.symbol or not self.source:
            raise ValueError("Некорректный индекс")

        if not self.price.is_finite() or self.price <= 0:
            raise ValueError("Некорректная цена индекса")

        if self.timestamp_ms < 0:
            raise ValueError("Некорректное время индекса")

        _validate_times(self)
