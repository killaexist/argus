"""Бенчмарки стратегий: no-trade, Buy & Hold, простая стратегия, без ИИ."""

from decimal import Decimal

from .backtest import run_backtest
from .domain import Candle
from .indicators import sma
from .performance import money, summarize_trades, trade_pnl
from .policy import is_active
from .risk import RiskLimits


DAY_MS = 86_400_000


def _active(
    candles_by_key: dict,
) -> dict[tuple[str, str], list[Candle]]:
    return {
        key: sorted(candles, key=lambda candle: candle.timestamp_ms)
        for key, candles in candles_by_key.items()
        if len(key) == 2 and is_active(key[0], key[1]) and candles
    }


def _trade(
    key: tuple[str, str],
    entry: Decimal,
    exit_price: Decimal,
    quantity: Decimal,
    opened_at_ms: int,
    closed_at_ms: int,
    reason: str,
    fee_rate: Decimal,
    slippage: Decimal,
    spread: Decimal,
) -> dict:
    gross, fees, funding, net = trade_pnl(
        entry, exit_price, quantity, 1,
        fee_rate, slippage, Decimal(0),
        opened_at_ms, closed_at_ms, spread=spread,
    )
    symbol, category = key
    return {
        "symbol": symbol,
        "category": category,
        "side": "buy",
        "confidence": "benchmark",
        "entry": entry,
        "exit_price": exit_price,
        "quantity": quantity,
        "opened_at_ms": opened_at_ms,
        "closed_at_ms": closed_at_ms,
        "horizon_minutes": 240,
        "close_reason": reason,
        "gross_pnl": gross,
        "fees": fees,
        "funding": funding,
        "net_pnl": net,
    }


def _costs(config: dict) -> tuple[Decimal, Decimal, Decimal]:
    limits = RiskLimits.from_config(config.get("risk", {}))
    backtest_config = config.get("backtest", {})
    spread_bps = Decimal(str(backtest_config.get("spread_bps", 0)))
    return (
        limits.spot_fee,
        limits.slippage,
        spread_bps / Decimal(10_000),
    )


def _public_trades(trades: list[dict]) -> list[dict]:
    return [
        {
            key: str(value) if isinstance(value, Decimal) else value
            for key, value in trade.items()
        }
        for trade in trades
    ]


def _result(
    name: str,
    trades: list[dict],
    initial_equity: Decimal,
) -> dict:
    summary = summarize_trades(_public_trades(trades), initial_equity)
    ending = Decimal(summary["ending_equity"])
    return_percent = (
        round(float((ending / initial_equity - 1) * Decimal(100)), 6)
        if initial_equity > 0 else 0.0
    )
    return {
        "name": name,
        "summary": summary,
        "ending_equity": summary["ending_equity"],
        "return_percent": return_percent,
        "trades": _public_trades(trades),
    }


def no_trade(initial_equity: Decimal) -> dict:
    return _result("no_trade", [], initial_equity)


def buy_and_hold(
    candles_by_key: dict,
    config: dict,
    initial_equity: Decimal,
) -> dict:
    timelines = _active(candles_by_key)
    fee_rate, slippage, spread = _costs(config)

    if not timelines:
        return _result("buy_and_hold", [], initial_equity)

    allocation = initial_equity / Decimal(len(timelines))
    trades = []

    for key, candles in timelines.items():
        first = candles[0]
        last = candles[-1]
        quantity = allocation / first.close
        trades.append(_trade(
            key,
            first.close,
            last.close,
            quantity,
            first.timestamp_ms,
            last.timestamp_ms + last.interval * 60_000,
            "buy_and_hold",
            fee_rate,
            slippage,
            spread,
        ))

    return _result("buy_and_hold", trades, initial_equity)


def simple_strategy(
    candles_by_key: dict,
    config: dict,
    initial_equity: Decimal,
) -> dict:
    timelines = _active(candles_by_key)
    fee_rate, slippage, spread = _costs(config)

    if not timelines:
        return _result("simple_strategy", [], initial_equity)

    allocation = initial_equity / Decimal(len(timelines))
    trades = []

    for key, candles in timelines.items():
        entry = None

        for index, candle in enumerate(candles):
            if index < 20:
                continue

            closes = [item.close for item in candles[:index + 1]]
            average = sma(closes, 20)

            if entry is None and candle.close > average:
                entry = (candle, index)
            elif entry is not None and candle.close < average:
                opened_candle, _ = entry
                quantity = allocation / opened_candle.close
                trades.append(_trade(
                    key,
                    opened_candle.close,
                    candle.close,
                    quantity,
                    opened_candle.timestamp_ms
                    + opened_candle.interval * 60_000,
                    candle.timestamp_ms + candle.interval * 60_000,
                    "sma20_cross",
                    fee_rate,
                    slippage,
                    spread,
                ))
                entry = None

        if entry is not None:
            opened_candle, _ = entry
            last = candles[-1]
            quantity = allocation / opened_candle.close
            trades.append(_trade(
                key,
                opened_candle.close,
                last.close,
                quantity,
                opened_candle.timestamp_ms
                + opened_candle.interval * 60_000,
                last.timestamp_ms + last.interval * 60_000,
                "end_of_data",
                fee_rate,
                slippage,
                spread,
            ))

    trades.sort(key=lambda item: item["opened_at_ms"])
    return _result("simple_strategy", trades, initial_equity)


def no_ai(
    candles_by_key: dict,
    config: dict,
    initial_equity: Decimal,
) -> dict:
    result = run_backtest(candles_by_key, config, initial_equity)
    ending = Decimal(result["summary"]["ending_equity"])
    return_percent = (
        round(float((ending / initial_equity - 1) * Decimal(100)), 6)
        if initial_equity > 0 else 0.0
    )
    return {
        "name": "no_ai",
        "summary": result["summary"],
        "ending_equity": result["summary"]["ending_equity"],
        "return_percent": return_percent,
        "trades": result["trades"],
    }


def run_benchmarks(
    candles_by_key: dict,
    config: dict,
    initial_equity: Decimal,
) -> dict:
    results = {
        "no_trade": no_trade(initial_equity),
        "buy_and_hold": buy_and_hold(
            candles_by_key, config, initial_equity
        ),
        "simple_strategy": simple_strategy(
            candles_by_key, config, initial_equity
        ),
        "no_ai": no_ai(candles_by_key, config, initial_equity),
    }
    ranking = sorted(
        (
            {
                "name": name,
                "ending_equity": item["ending_equity"],
                "return_percent": item["return_percent"],
            }
            for name, item in results.items()
        ),
        key=lambda item: Decimal(item["ending_equity"]),
        reverse=True,
    )
    return {
        "benchmarks": results,
        "ranking": ranking,
        "initial_equity": money(initial_equity),
    }
