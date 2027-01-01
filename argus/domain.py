"""Общие структуры рыночных данных."""

from dataclasses import dataclass
from datetime import UTC, datetime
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
    source_type: str = "unknown"
    source_reliability: str = "low"
    verified: bool = False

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

        if not self.source_type:
            raise ValueError("Некорректный тип источника новости")

        if self.source_reliability not in (
            "high", "medium", "low", "unknown"
        ):
            raise ValueError("Некорректная надёжность источника")

        if not isinstance(self.verified, bool):
            raise ValueError("verified должен быть bool")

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


@dataclass(frozen=True, slots=True)
class Trade:
    symbol: str
    trade_id: str
    side: str
    price: Decimal
    quantity: Decimal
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
        if not self.symbol or not self.trade_id:
            raise ValueError("Некорректная сделка")

        if self.side not in ("buy", "sell"):
            raise ValueError("Некорректная сторона сделки")

        if (
            not self.price.is_finite()
            or not self.quantity.is_finite()
            or self.price <= 0
            or self.quantity <= 0
        ):
            raise ValueError("Некорректные цена или объём сделки")

        if self.timestamp_ms < 0:
            raise ValueError("Некорректное время сделки")

        _validate_times(self)


@dataclass(frozen=True, slots=True)
class OrderBookUpdate:
    symbol: str
    timestamp_ms: int
    update_id: int
    kind: str
    bids: tuple[tuple[Decimal, Decimal], ...] = ()
    asks: tuple[tuple[Decimal, Decimal], ...] = ()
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
        if not self.symbol or self.kind not in ("snapshot", "delta"):
            raise ValueError("Некорректное обновление стакана")

        if self.timestamp_ms < 0 or self.update_id < 0:
            raise ValueError("Некорректные метаданные стакана")

        for levels in (self.bids, self.asks):
            for price, size in levels:
                if (
                    not price.is_finite()
                    or not size.is_finite()
                    or price <= 0
                    or size < 0
                ):
                    raise ValueError("Некорректный уровень стакана")

        _validate_times(self)


@dataclass(frozen=True, slots=True)
class Ticker:
    symbol: str
    timestamp_ms: int
    last_price: Decimal
    volume_24h: Decimal
    turnover_24h: Decimal
    change_24h_percent: Decimal
    bid_price: Decimal | None = None
    bid_size: Decimal | None = None
    ask_price: Decimal | None = None
    ask_size: Decimal | None = None
    high_24h: Decimal | None = None
    low_24h: Decimal | None = None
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
        if not self.symbol:
            raise ValueError("Некорректный тикер")

        if not self.last_price.is_finite() or self.last_price <= 0:
            raise ValueError("Некорректная цена тикера")

        if (
            not self.volume_24h.is_finite()
            or not self.turnover_24h.is_finite()
            or self.volume_24h < 0
            or self.turnover_24h < 0
            or not self.change_24h_percent.is_finite()
        ):
            raise ValueError("Некорректные объёмы тикера")

        for value in (self.bid_price, self.ask_price):
            if value is not None and (not value.is_finite() or value <= 0):
                raise ValueError("Некорректная котировка тикера")

        for value in (self.bid_size, self.ask_size):
            if value is not None and (not value.is_finite() or value < 0):
                raise ValueError("Некорректный размер котировки")

        if self.timestamp_ms < 0:
            raise ValueError("Некорректное время тикера")

        _validate_times(self)


def _date_ms(value: str) -> int:
    moment = datetime.strptime(value, "%Y-%m-%d").replace(tzinfo=UTC)
    return int(moment.timestamp() * 1000)


@dataclass(frozen=True, slots=True)
class MacroObservation:
    series_id: str
    category: str
    observation_date: str
    realtime_start: str
    realtime_end: str
    value: Decimal
    source: str = "fred"
    occurred_at_ms: int = -1
    published_at_ms: int = -1
    received_at_ms: int = -1
    available_at_ms: int = -1

    def __post_init__(self) -> None:
        try:
            occurred = _date_ms(self.observation_date)
            available = _date_ms(self.realtime_start)
        except ValueError:
            occurred = -1
            available = -1

        for name, fallback in (
            ("occurred_at_ms", occurred),
            ("published_at_ms", available),
            ("received_at_ms", available),
            ("available_at_ms", available),
        ):
            if getattr(self, name) < 0:
                object.__setattr__(self, name, fallback)

    def validate(self) -> None:
        if (
            not self.series_id
            or not self.category
            or not self.source
            or not self.observation_date
            or not self.realtime_start
            or not self.realtime_end
        ):
            raise ValueError("Некорректное макронаблюдение")

        try:
            _date_ms(self.observation_date)
            start = _date_ms(self.realtime_start)
            end = _date_ms(self.realtime_end)
        except ValueError as error:
            raise ValueError("Некорректная дата макронаблюдения") from error

        if start > end:
            raise ValueError("Некорректный интервал винтажа")

        if not self.value.is_finite():
            raise ValueError("Некорректное значение макронаблюдения")

        _validate_times(self)
