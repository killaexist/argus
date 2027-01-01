"""Технические признаки по закрытым свечам."""

from decimal import Decimal
from itertools import pairwise
from statistics import pstdev

from .domain import Candle


MIN_CANDLES = 50


def ema_series(values: list[Decimal], period: int) -> list[Decimal]:
    if period <= 0 or len(values) < period:
        raise ValueError("Недостаточно данных для EMA")

    result = sum(values[:period]) / Decimal(period)
    alpha = Decimal(2) / Decimal(period + 1)
    series = [result]

    for value in values[period:]:
        result += alpha * (value - result)
        series.append(result)

    return series


def ema(values: list[Decimal], period: int) -> Decimal:
    return ema_series(values, period)[-1]


def sma(values: list[Decimal], period: int) -> Decimal:
    if period <= 0 or len(values) < period:
        raise ValueError("Недостаточно данных для SMA")

    return sum(values[-period:]) / Decimal(period)


def bollinger(
    closes: list[Decimal],
    period: int = 20,
    width: Decimal = Decimal(2),
) -> tuple[Decimal, Decimal, Decimal]:
    if period <= 0 or len(closes) < period:
        raise ValueError("Недостаточно данных для Bollinger")

    window = closes[-period:]
    middle = sum(window) / Decimal(period)
    variance = sum(
        (value - middle) ** 2 for value in window
    ) / Decimal(period)
    deviation = variance.sqrt()
    band = width * deviation
    return middle, middle + band, middle - band


def macd(
    closes: list[Decimal],
    fast: int = 12,
    slow: int = 26,
    signal: int = 9,
) -> tuple[Decimal, Decimal, Decimal]:
    if fast <= 0 or slow <= 0 or signal <= 0 or fast >= slow:
        raise ValueError("Некорректные периоды MACD")

    fast_series = ema_series(closes, fast)
    slow_series = ema_series(closes, slow)
    aligned_fast = fast_series[-len(slow_series):]
    line = [
        fast_value - slow_value
        for fast_value, slow_value in zip(
            aligned_fast, slow_series, strict=True
        )
    ]
    signal_series = ema_series(line, signal)
    macd_value = line[-1]
    signal_value = signal_series[-1]
    return macd_value, signal_value, macd_value - signal_value


def vwap(candles: list[Candle], period: int | None = None) -> Decimal:
    if not candles:
        raise ValueError("Нужны свечи для VWAP")

    window = candles[-period:] if period is not None else candles

    if period is not None and period <= 0:
        raise ValueError("Некорректный период VWAP")

    total_volume = Decimal(0)
    weighted = Decimal(0)

    for candle in window:
        if candle.volume < 0:
            raise ValueError("Отрицательный объём в VWAP")

        typical = (candle.high + candle.low + candle.close) / Decimal(3)
        weighted += typical * candle.volume
        total_volume += candle.volume

    if total_volume <= 0:
        raise ValueError("Нулевой объём в VWAP")

    return weighted / total_volume


def _smooth_wilder(values: list[Decimal], period: int) -> list[Decimal]:
    if len(values) < period:
        raise ValueError("Недостаточно данных для сглаживания")

    current = sum(values[:period], Decimal(0))
    result = [current]

    for value in values[period:]:
        current = current - current / Decimal(period) + value
        result.append(current)

    return result


def adx(candles: list[Candle], period: int = 14) -> Decimal:
    if period <= 0 or len(candles) < 2 * period:
        raise ValueError("Недостаточно данных для ADX")

    true_ranges = []
    plus_moves = []
    minus_moves = []

    for previous, current in pairwise(candles):
        up_move = current.high - previous.high
        down_move = previous.low - current.low
        plus_moves.append(
            up_move if up_move > down_move and up_move > 0 else Decimal(0)
        )
        minus_moves.append(
            down_move if down_move > up_move and down_move > 0
            else Decimal(0)
        )
        true_ranges.append(max(
            current.high - current.low,
            abs(current.high - previous.close),
            abs(current.low - previous.close),
        ))

    smoothed_tr = _smooth_wilder(true_ranges, period)
    smoothed_plus = _smooth_wilder(plus_moves, period)
    smoothed_minus = _smooth_wilder(minus_moves, period)
    dx_values = []

    for tr_value, plus_value, minus_value in zip(
        smoothed_tr, smoothed_plus, smoothed_minus, strict=True
    ):
        if tr_value <= 0:
            dx_values.append(Decimal(0))
            continue

        di_plus = Decimal(100) * plus_value / tr_value
        di_minus = Decimal(100) * minus_value / tr_value
        total = di_plus + di_minus
        dx_values.append(
            Decimal(0) if total == 0
            else Decimal(100) * abs(di_plus - di_minus) / total
        )

    value = sum(dx_values[:period]) / Decimal(period)

    for dx_value in dx_values[period:]:
        value = (
            value * (period - 1) + dx_value
        ) / Decimal(period)

    return value


def volatility_percent(
    closes: list[Decimal], period: int = 20
) -> float:
    if period <= 0 or len(closes) < period + 1:
        raise ValueError("Недостаточно данных для волатильности")

    window = closes[-(period + 1):]
    returns = [
        float((right / left - Decimal(1)) * Decimal(100))
        for left, right in pairwise(window)
    ]
    return pstdev(returns)


def select_available_candles(
    candles: list[Candle], as_of_ms: int
) -> list[Candle]:
    return [
        candle for candle in candles
        if candle.available_at_ms <= as_of_ms
    ]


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


def build_features(
    candles: list[Candle], as_of_ms: int | None = None
) -> dict:
    if as_of_ms is not None:
        candles = select_available_candles(candles, as_of_ms)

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
    macd_value, signal_value, histogram = macd(closes)
    middle, upper, lower = bollinger(closes)
    adx_value = adx(candles)

    return {
        "rsi_14": round(float(rsi(closes)), 2),
        "atr_14": str(round(average_range, 8)),
        "atr_percent": round(float(average_range / latest.close * 100), 4),
        "sma_20": str(round(sma(closes, 20), 8)),
        "ema_20": str(round(fast, 8)),
        "ema_50": str(round(slow, 8)),
        "macd": str(round(macd_value, 8)),
        "macd_signal": str(round(signal_value, 8)),
        "macd_histogram": str(round(histogram, 8)),
        "vwap_20": str(round(vwap(candles, 20), 8)),
        "bollinger_middle": str(round(middle, 8)),
        "bollinger_upper": str(round(upper, 8)),
        "bollinger_lower": str(round(lower, 8)),
        "adx_14": round(float(adx_value), 2),
        "volatility_20_percent": round(
            volatility_percent(closes), 6
        ),
        "trend": trend,
        "last_open_ms": latest.timestamp_ms,
    }
