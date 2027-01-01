"""Детерминированный бэктест трендовой стратегии по истории свечей."""

from datetime import UTC, datetime
from decimal import Decimal

from .domain import Candle
from .indicators import atr, ema, rsi
from .performance import (
    calibration,
    monthly_breakdown,
    summarize_trades,
    trade_pnl,
)
from .policy import is_active
from .risk import AccountState, RiskLimits, TradeIdea, evaluate


DAY_MS = 86_400_000


def _exit_level(position: dict, candle, interval_ms: int):
    direction = 1 if position["side"] == "buy" else -1
    stop = position["stop"]
    target = position["target"]

    if direction > 0:
        if candle.low <= stop:
            return min(candle.open, stop), "stop", (
                candle.timestamp_ms + interval_ms
            )
        if candle.high >= target:
            return target, "target", candle.timestamp_ms + interval_ms
    else:
        if candle.high >= stop:
            return max(candle.open, stop), "stop", (
                candle.timestamp_ms + interval_ms
            )
        if candle.low <= target:
            return target, "target", candle.timestamp_ms + interval_ms

    closed_ms = candle.timestamp_ms + interval_ms
    deadline = position["opened_at_ms"] + position["horizon_days"] * DAY_MS

    if closed_ms >= deadline:
        return candle.close, "horizon", closed_ms

    return None


def _public_trade(trade: dict) -> dict:
    return {
        key: str(value) if isinstance(value, Decimal) else value
        for key, value in trade.items()
    }


def run_backtest(
    candles_by_key: dict,
    config: dict,
    initial_equity: Decimal,
) -> dict:

    active = {
        key: value for key, value in candles_by_key.items()
        if len(key) == 2 and is_active(key[0], key[1]) and value
    }

    if not active:
        return {
            "summary": summarize_trades([], initial_equity),
            "monthly": {},
            "calibration": calibration([], 10),
            "trades": [],
            "interval_minutes": None,
            "symbols": [],
        }

    limits = RiskLimits.from_config(config.get("risk", {}))
    backtest_config = config.get("backtest", {})
    horizon_days = int(backtest_config.get("horizon_days", 7))
    min_history = int(backtest_config.get("min_history", 60))
    min_samples = int(backtest_config.get("min_calibration_samples", 10))
    default_funding = Decimal(
        str(backtest_config.get("funding_rate", "0.0001"))
    )

    timelines = {
        key: sorted(candles, key=lambda candle: candle.timestamp_ms)
        for key, candles in active.items()
    }

    first = next(iter(timelines.values()))[0]
    interval_ms = first.interval * 60_000
    maps = {
        key: {candle.timestamp_ms: candle for candle in candles}
        for key, candles in timelines.items()
    }
    histories: dict[str, list[Candle]] = {key: [] for key in timelines}
    times = sorted({
        timestamp
        for key in maps
        for timestamp in maps[key]
    })

    open_map: dict[str, dict] = {}
    trades = []
    realized = Decimal(0)
    equity = initial_equity
    daily_pnl = Decimal(0)
    monthly_pnl = Decimal(0)
    current_day = None
    current_month = None

    for timestamp in times:
        moment = datetime.fromtimestamp(timestamp / 1000, tz=UTC)
        day = moment.strftime("%Y-%m-%d")
        month = moment.strftime("%Y-%m")

        if month != current_month:
            current_month = month
            monthly_pnl = Decimal(0)

        if day != current_day:
            current_day = day
            daily_pnl = Decimal(0)

        bars = {
            key: maps[key][timestamp]
            for key in maps
            if timestamp in maps[key]
        }

        for key, candle in bars.items():
            histories[key].append(candle)

        for key, candle in bars.items():
            position = open_map.get(key)

            if not position:
                continue

            exit_data = _exit_level(position, candle, interval_ms)

            if not exit_data:
                continue

            exit_price, reason, closed_ms = exit_data
            direction = 1 if position["side"] == "buy" else -1
            gross, fees, funding, net = trade_pnl(
                position["entry"],
                exit_price,
                position["quantity"],
                direction,
                position["fee_rate"],
                position["slippage"],
                position["funding_rate"],
                position["opened_at_ms"],
                closed_ms,
            )
            trade = {
                "symbol": position["symbol"],
                "category": position["category"],
                "side": position["side"],
                "confidence": position["confidence"],
                "entry": position["entry"],
                "exit_price": exit_price,
                "quantity": position["quantity"],
                "opened_at_ms": position["opened_at_ms"],
                "closed_at_ms": closed_ms,
                "horizon_days": position["horizon_days"],
                "close_reason": reason,
                "gross_pnl": gross,
                "fees": fees,
                "funding": funding,
                "net_pnl": net,
            }
            trades.append(_public_trade(trade))
            realized += net
            equity = max(initial_equity + realized, Decimal(0))
            daily_pnl += net
            monthly_pnl += net
            del open_map[key]

        for key, candle in bars.items():
            if key in open_map:
                continue

            history = histories[key]

            if len(history) < min_history:
                continue

            symbol, category = key
            closes = [item.close for item in history]
            fast = ema(closes, 20)
            slow = ema(closes, 50)
            rsi_value = rsi(closes, 14)
            atr_value = atr(history, 14)

            if atr_value <= 0:
                continue

            side = None

            if candle.close > fast > slow and 35 <= rsi_value <= 75:
                side = "buy"
            elif (
                category == "linear"
                and candle.close < fast < slow
                and 25 <= rsi_value <= 65
            ):
                side = "sell"

            if side is None:
                continue

            entry = candle.close

            if side == "buy":
                stop = entry - Decimal("1.5") * atr_value
                target = entry + Decimal("2.8") * atr_value
            else:
                stop = entry + Decimal("1.5") * atr_value
                target = entry - Decimal("2.8") * atr_value

            if stop <= 0 or target <= 0:
                continue

            previous = history[-21:-1]
            average_volume = (
                sum((item.volume for item in previous), Decimal(0))
                / Decimal(len(previous))
                if previous else Decimal(0)
            )
            relative_volume = (
                float(candle.volume / average_volume)
                if average_volume > 0 else 0.0
            )
            rsi_good = (
                45 <= rsi_value <= 65
                if side == "buy"
                else 35 <= rsi_value <= 55
            )

            if rsi_good and relative_volume >= 1.0:
                confidence = "high"
            elif rsi_good or relative_volume >= 1.0:
                confidence = "medium"
            else:
                confidence = "low"

            funding_rate = (
                default_funding if category == "linear" else Decimal(0)
            )
            idea = TradeIdea(
                symbol=symbol,
                category=category,
                side=side,
                entry=entry,
                stop=stop,
                target=target,
                horizon_days=horizon_days,
                funding_rate=funding_rate,
            )
            exposure = sum(
                (
                    item["entry"] * item["quantity"]
                    for item in open_map.values()
                ),
                Decimal(0),
            )
            account = AccountState(
                equity=equity,
                exposure=exposure,
                open_positions=len(open_map),
                daily_pnl=daily_pnl,
                monthly_pnl=monthly_pnl,
            )
            risk = evaluate(idea, account, limits)

            if not risk.approved:
                continue

            fee_rate = (
                limits.spot_fee
                if category == "spot"
                else limits.linear_fee
            )
            open_map[key] = {
                "symbol": symbol,
                "category": category,
                "side": side,
                "confidence": confidence,
                "entry": entry,
                "stop": stop,
                "target": target,
                "quantity": risk.quantity,
                "opened_at_ms": timestamp + interval_ms,
                "horizon_days": horizon_days,
                "funding_rate": funding_rate,
                "fee_rate": fee_rate,
                "slippage": limits.slippage,
            }

    for key, position in list(open_map.items()):
        last = timelines[key][-1]
        closed_ms = last.timestamp_ms + interval_ms
        direction = 1 if position["side"] == "buy" else -1
        gross, fees, funding, net = trade_pnl(
            position["entry"],
            last.close,
            position["quantity"],
            direction,
            position["fee_rate"],
            position["slippage"],
            position["funding_rate"],
            position["opened_at_ms"],
            closed_ms,
        )
        trade = {
            "symbol": position["symbol"],
            "category": position["category"],
            "side": position["side"],
            "confidence": position["confidence"],
            "entry": position["entry"],
            "exit_price": last.close,
            "quantity": position["quantity"],
            "opened_at_ms": position["opened_at_ms"],
            "closed_at_ms": closed_ms,
            "horizon_days": position["horizon_days"],
            "close_reason": "end_of_data",
            "gross_pnl": gross,
            "fees": fees,
            "funding": funding,
            "net_pnl": net,
        }
        trades.append(_public_trade(trade))

    trades.sort(key=lambda item: item["opened_at_ms"])

    return {
        "summary": summarize_trades(trades, initial_equity),
        "monthly": monthly_breakdown(trades, initial_equity),
        "calibration": calibration(trades, min_samples),
        "trades": trades,
        "interval_minutes": first.interval,
        "symbols": sorted(
            f"{category}:{symbol}" for symbol, category in timelines
        ),
    }
