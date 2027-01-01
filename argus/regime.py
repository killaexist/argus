"""Режим рынка простыми правилами."""

from decimal import Decimal
from itertools import pairwise

from .domain import Candle
from .indicators import (
    atr,
    ema,
    select_available_candles,
    volatility_percent,
)


REGIMES = ("trend_up", "trend_down", "range", "high_vol", "unknown")


def _valid_series(candles: list[Candle]) -> bool:
    if not candles:
        return False

    latest = candles[-1]
    step = latest.interval * 60_000

    for candle in candles:
        if (
            candle.symbol != latest.symbol
            or candle.category != latest.category
            or candle.interval != latest.interval
        ):
            return False

    for left, right in pairwise(candles):
        if right.timestamp_ms - left.timestamp_ms != step:
            return False

    return True


def classify_regime(
    candles: list[Candle],
    as_of_ms: int | None = None,
    high_volatility_percent: float = 2.0,
    high_atr_percent: float = 5.0,
    minimum_candles: int = 50,
) -> str:
    if as_of_ms is not None:
        candles = select_available_candles(candles, as_of_ms)

    if (
        len(candles) < minimum_candles
        or not _valid_series(candles)
        or candles[-1].close <= 0
    ):
        return "unknown"

    closes = [candle.close for candle in candles]

    try:
        fast = ema(closes, 20)
        slow = ema(closes, 50)
        volatility = volatility_percent(closes, 20)
        average_range = atr(candles)
    except ValueError:
        return "unknown"

    latest = candles[-1].close
    atr_percent = float(average_range / latest * Decimal(100))

    if (
        volatility >= high_volatility_percent
        or atr_percent >= high_atr_percent
    ):
        return "high_vol"

    if latest > fast > slow:
        return "trend_up"

    if latest < fast < slow:
        return "trend_down"

    return "range"


def regime_details(
    candles: list[Candle],
    as_of_ms: int | None = None,
    high_volatility_percent: float = 2.0,
    high_atr_percent: float = 5.0,
) -> dict:
    if as_of_ms is not None:
        candles = select_available_candles(candles, as_of_ms)

    regime = classify_regime(
        candles,
        high_volatility_percent=high_volatility_percent,
        high_atr_percent=high_atr_percent,
    )
    result: dict = {"regime": regime}

    if regime == "unknown" or not candles:
        return result

    closes = [candle.close for candle in candles]
    latest = candles[-1]
    average_range = atr(candles)
    result.update({
        "volatility_20_percent": round(
            volatility_percent(closes, 20), 6
        ),
        "atr_percent": round(
            float(average_range / latest.close * Decimal(100)), 4
        ),
        "ema_20": str(round(ema(closes, 20), 8)),
        "ema_50": str(round(ema(closes, 50), 8)),
    })
    return result
