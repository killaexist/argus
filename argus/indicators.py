"""Технические признаки по закрытым свечам."""

from decimal import Decimal
from itertools import pairwise

from .domain import Candle


MIN_CANDLES = 50


def ema(values: list[Decimal], period: int) -> Decimal:
    if period <= 0 or len(values) < period:
        raise ValueError("Недостаточно данных для EMA")

    result = sum(values[:period]) / Decimal(period)
    alpha = Decimal(2) / Decimal(period + 1)

    for value in values[period:]:
        result += alpha * (value - result)

    return result


def _wilder(values: list[Decimal], period: int) -> Decimal:
    if period <= 0 or len(values) < period:
        raise ValueError("Недостаточно данных для сглаживания")

    result = sum(values[:period]) / Decimal(period)

    for value in values[period:]:
        result = (result * (period - 1) + value) / Decimal(period)

    return result


def rsi(closes: list[Decimal], period: int = 14) -> Decimal:
    changes = [b - a for a, b in pairwise(closes)]
    gain = _wilder([max(c, Decimal(0)) for c in changes], period)
    loss = _wilder([max(-c, Decimal(0)) for c in changes], period)

    if gain + loss == 0:
        return Decimal(50)

    return Decimal(100) * gain / (gain + loss)


def atr(candles: list[Candle], period: int = 14) -> Decimal:
    ranges = [
        max(
            current.high - current.low,
            abs(current.high - previous.close),
            abs(current.low - previous.close),
        )
        for previous, current in pairwise(candles)
    ]

    return _wilder(ranges, period)


def build_features(candles: list[Candle]) -> dict:
    if len(candles) < MIN_CANDLES:
        raise ValueError(
            f"Для признаков требуется минимум {MIN_CANDLES} свечей"
        )

    latest = candles[-1]
    step = latest.interval * 60_000

    for left, right in pairwise(candles):
        if (
            right.symbol != left.symbol
            or right.category != left.category
            or right.interval != left.interval
            or right.timestamp_ms - left.timestamp_ms != step
        ):
            raise ValueError("Разрыв или смешение рядов свечей")

    closes = [c.close for c in candles]
    fast = ema(closes, 20)
    slow = ema(closes, 50)
    trend = "flat"

    if latest.close > fast > slow:
        trend = "up"
    elif latest.close < fast < slow:
        trend = "down"

    average_range = atr(candles)

    return {
        "rsi_14": round(float(rsi(closes)), 2),
        "atr_14": str(round(average_range, 8)),
        "atr_percent": round(float(average_range / latest.close * 100), 4),
        "ema_20": str(round(fast, 8)),
        "ema_50": str(round(slow, 8)),
        "trend": trend,
        "last_open_ms": latest.timestamp_ms,
    }
