"""Базовые математические показатели рынка."""

from datetime import UTC, datetime
from decimal import Decimal
from itertools import pairwise
from statistics import pstdev

from .domain import Candle, FundingRate, OpenInterest
from .indicators import select_available_candles


def analyze(
    candles: list[Candle], as_of_ms: int | None = None
) -> dict:
    if as_of_ms is not None:
        candles = select_available_candles(candles, as_of_ms)

    if len(candles) < 21:
        raise ValueError(
            "Для расчёта требуется минимум 21 закрытая свеча"
        )

    latest = candles[-1]
    previous = candles[-2]

    interval_ms = latest.interval * 60_000

    window = candles[-21:]

    for candle in window:
        candle.validate()

        if (
            candle.symbol != latest.symbol
            or candle.interval != latest.interval
            or candle.category != latest.category
        ):
            raise ValueError("Смешаны разные инструменты или интервалы")

    for left, right in pairwise(window):
        if right.timestamp_ms - left.timestamp_ms != interval_ms:
            raise ValueError(
                "Обнаружен пропуск или дубликат свечей"
            )

    closes = [c.close for c in candles[-20:]]

    sma_20 = sum(closes) / Decimal(20)

    change_percent = (
        latest.close / previous.close - Decimal(1)
    ) * Decimal(100)

    historical_volume = sum(
        c.volume for c in candles[-21:-1]
    ) / Decimal(20)

    relative_volume = None

    if historical_volume > 0:
        relative_volume = float(
            latest.volume / historical_volume
        )

    returns = [
        float((right.close / left.close - 1) * 100)
        for left, right in pairwise(window)
    ]

    volatility = pstdev(returns)

    close_time = datetime.fromtimestamp(
        (latest.timestamp_ms + interval_ms) / 1000,
        tz=UTC,
    ).isoformat()

    return {
        "symbol": latest.symbol,
        "category": latest.category,
        "interval_minutes": latest.interval,
        "last_closed_at": close_time,
        "last_close": str(latest.close),
        "change_percent": round(float(change_percent), 6),
        "sma_20": str(sma_20),
        "relative_volume_20": (
            round(relative_volume, 4)
            if relative_volume is not None
            else None
        ),
        "volatility_20_percent": round(volatility, 6),
        "candles_analyzed": len(candles),
        "signal": "RESEARCH_ONLY",
    }


def analyze_derivatives(
    funding: list[FundingRate],
    open_interest: list[OpenInterest],
) -> dict:

    result: dict[str, str | float | None] = {
        "funding_rate_last": None,
        "funding_rate_avg": None,
        "open_interest_last": None,
        "open_interest_change_percent": None,
    }

    if funding:
        rates = [item.rate for item in funding]

        result["funding_rate_last"] = str(rates[-1])
        result["funding_rate_avg"] = str(
            sum(rates) / Decimal(len(rates))
        )

    if open_interest:
        first = open_interest[0].value
        last = open_interest[-1].value

        result["open_interest_last"] = str(last)

        if first > 0:
            result["open_interest_change_percent"] = round(
                float((last / first - Decimal(1)) * Decimal(100)),
                6,
            )

    return result
