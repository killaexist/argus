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
    deadline = position["opened_at_ms"] + position["horizon_minutes"] * 60_000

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
    trade_start_ms: int | None = None,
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
            "execution": {
                "spread_bps": "0",
                "delay_bars": 0,
                "max_participation_rate": "1",
            },
        }

    limits = RiskLimits.from_config(config.get("risk", {}))
    backtest_config = config.get("backtest", {})
    horizon_minutes = int(backtest_config.get("horizon_minutes", 240))
    min_history = int(backtest_config.get("min_history", 60))
    min_samples = int(backtest_config.get("min_calibration_samples", 10))
    default_funding = Decimal(
        str(backtest_config.get("funding_rate", "0.0001"))
    )
    spread_bps = Decimal(
        str(backtest_config.get("spread_bps", 0))
    )
    delay_bars = int(backtest_config.get("execution_delay_bars", 0))
    max_participation = Decimal(
        str(backtest_config.get("max_participation_rate", 1))
    )

    if (
        spread_bps < 0
        or delay_bars < 0
        or max_participation <= 0
        or max_participation > 1
    ):
        raise ValueError("Некорректные параметры издержек бэктеста")

    spread_rate = spread_bps / Decimal(10_000)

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
    pending_map: dict[str, dict] = {}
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

        for key in list(pending_map):
            order = pending_map[key]
            candle = bars.get(key)

            if candle is None or timestamp < order["execute_at_ms"]:
                continue

            del pending_map[key]

            if key in open_map:
                continue

            entry = candle.open
            side = order["side"]
            atr_value = order["atr_value"]

            if side == "buy":
                stop = entry - Decimal("1.5") * atr_value
                target = entry + Decimal("2.8") * atr_value
            else:
                stop = entry + Decimal("1.5") * atr_value
                target = entry - Decimal("2.8") * atr_value

            if stop <= 0 or target <= 0:
                continue

            idea = TradeIdea(
                symbol=order["symbol"],
                category=order["category"],
                side=side,
                entry=entry,
                stop=stop,
                target=target,
                horizon_minutes=order["horizon_minutes"],
                funding_rate=order["funding_rate"],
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

            liquidity = candle.volume * max_participation
            quantity = min(risk.quantity, liquidity)

            if quantity <= 0:
                continue

            open_map[key] = {
                "symbol": order["symbol"],
                "category": order["category"],
                "side": side,
                "confidence": order["confidence"],
                "entry": entry,
                "stop": stop,
                "target": target,
                "quantity": quantity,
                "requested_quantity": risk.quantity,
                "partial_fill": quantity < risk.quantity,
                "opened_at_ms": timestamp,
                "horizon_minutes": order["horizon_minutes"],
                "funding_rate": order["funding_rate"],
                "fee_rate": order["fee_rate"],
                "slippage": limits.slippage,
                "spread": spread_rate,
            }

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
                spread=position["spread"],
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
                "horizon_minutes": position["horizon_minutes"],
                "close_reason": reason,
                "requested_quantity": position["requested_quantity"],
                "filled_quantity": position["quantity"],
                "partial_fill": position["partial_fill"],
                "spread_cost": (
                    (position["entry"] + exit_price)
                    * position["quantity"] * position["spread"]
                ),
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
            if key in open_map or key in pending_map:
                continue

            if trade_start_ms is not None and timestamp < trade_start_ms:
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
                horizon_minutes=horizon_minutes,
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

            if delay_bars > 0:
                pending_map[key] = {
                    "symbol": symbol,
                    "category": category,
                    "side": side,
                    "confidence": confidence,
                    "atr_value": atr_value,
                    "execute_at_ms": timestamp + delay_bars * interval_ms,
                    "horizon_minutes": horizon_minutes,
                    "funding_rate": funding_rate,
                    "fee_rate": fee_rate,
                }
                continue

            liquidity = candle.volume * max_participation
            quantity = min(risk.quantity, liquidity)

            if quantity <= 0:
                continue

            open_map[key] = {
                "symbol": symbol,
                "category": category,
                "side": side,
                "confidence": confidence,
                "entry": entry,
                "stop": stop,
                "target": target,
                "quantity": quantity,
                "requested_quantity": risk.quantity,
                "partial_fill": quantity < risk.quantity,
                "opened_at_ms": timestamp + interval_ms,
                "horizon_minutes": horizon_minutes,
                "funding_rate": funding_rate,
                "fee_rate": fee_rate,
                "slippage": limits.slippage,
                "spread": spread_rate,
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
            spread=position["spread"],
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
            "horizon_minutes": position["horizon_minutes"],
            "close_reason": "end_of_data",
            "requested_quantity": position["requested_quantity"],
            "filled_quantity": position["quantity"],
            "partial_fill": position["partial_fill"],
            "spread_cost": (
                (position["entry"] + last.close)
                * position["quantity"] * position["spread"]
            ),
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
        "execution": {
            "spread_bps": str(spread_bps),
            "delay_bars": delay_bars,
            "max_participation_rate": str(max_participation),
        },
    }


def _active_timelines(candles_by_key: dict) -> dict:
    active = {
        key: sorted(candles, key=lambda candle: candle.timestamp_ms)
        for key, candles in candles_by_key.items()
        if len(key) == 2 and is_active(key[0], key[1]) and candles
    }
    return active


def _all_times(timelines: dict) -> list[int]:
    return sorted({
        candle.timestamp_ms
        for candles in timelines.values()
        for candle in candles
    })


def run_walk_forward(
    candles_by_key: dict,
    config: dict,
    initial_equity: Decimal,
    train_bars: int | None = None,
    test_bars: int | None = None,
    step_bars: int | None = None,
) -> dict:
    backtest_config = config.get("backtest", {})
    train_bars = int(
        train_bars
        if train_bars is not None
        else backtest_config.get("walk_forward_train_bars", 60)
    )
    test_bars = int(
        test_bars
        if test_bars is not None
        else backtest_config.get("walk_forward_test_bars", 30)
    )
    step_bars = int(step_bars if step_bars is not None else test_bars)

    if train_bars <= 0 or test_bars <= 0 or step_bars <= 0:
        raise ValueError("Окна walk-forward должны быть положительными")

    timelines = _active_timelines(candles_by_key)
    times = _all_times(timelines)
    min_samples = int(backtest_config.get("min_calibration_samples", 10))
    folds: list[dict] = []
    all_trades: list[dict] = []

    if len(times) >= train_bars + test_bars:
        for fold_start in range(
            0, len(times) - train_bars - test_bars + 1, step_bars
        ):
            test_start_index = fold_start + train_bars
            test_end_index = test_start_index + test_bars
            test_start_ms = times[test_start_index]
            test_end_ms = times[test_end_index - 1]
            sliced = {
                key: [
                    candle for candle in candles
                    if candle.timestamp_ms <= test_end_ms
                ]
                for key, candles in timelines.items()
            }
            result = run_backtest(
                sliced,
                config,
                initial_equity,
                trade_start_ms=test_start_ms,
            )
            folds.append({
                "fold": len(folds),
                "train_start_ms": times[fold_start],
                "test_start_ms": test_start_ms,
                "test_end_ms": test_end_ms,
                "summary": result["summary"],
                "trades": result["trades"],
            })
            all_trades.extend(result["trades"])

    all_trades.sort(key=lambda item: item["opened_at_ms"])
    first_interval = (
        next(iter(timelines.values()))[0].interval
        if timelines else None
    )
    return {
        "folds": folds,
        "summary": summarize_trades(all_trades, initial_equity),
        "monthly": monthly_breakdown(all_trades, initial_equity),
        "calibration": calibration(all_trades, min_samples),
        "trades": all_trades,
        "interval_minutes": first_interval,
        "symbols": sorted(
            f"{category}:{symbol}"
            for symbol, category in timelines
        ),
        "config": {
            "train_bars": train_bars,
            "test_bars": test_bars,
            "step_bars": step_bars,
        },
    }


def run_holdout(
    candles_by_key: dict,
    config: dict,
    initial_equity: Decimal,
    holdout_ratio: float | None = None,
) -> dict:
    backtest_config = config.get("backtest", {})
    ratio = float(
        holdout_ratio
        if holdout_ratio is not None
        else backtest_config.get("holdout_ratio", 0.2)
    )

    if not 0.0 < ratio < 1.0:
        raise ValueError("Доля holdout должна быть между 0 и 1")

    timelines = _active_timelines(candles_by_key)
    times = _all_times(timelines)

    if len(times) < 2:
        raise ValueError("Слишком мало данных для holdout")

    split_index = int(len(times) * (1.0 - ratio))
    split_index = min(len(times) - 1, max(1, split_index))
    test_start_ms = times[split_index]
    train_end_ms = times[split_index - 1]
    test_end_ms = times[-1]
    sliced = {
        key: [
            candle for candle in candles
            if candle.timestamp_ms <= test_end_ms
        ]
        for key, candles in timelines.items()
    }
    result = run_backtest(
        sliced,
        config,
        initial_equity,
        trade_start_ms=test_start_ms,
    )
    return {
        "summary": result["summary"],
        "monthly": result["monthly"],
        "calibration": result["calibration"],
        "trades": result["trades"],
        "interval_minutes": result["interval_minutes"],
        "symbols": result["symbols"],
        "split": {
            "holdout_ratio": ratio,
            "train_end_ms": train_end_ms,
            "test_start_ms": test_start_ms,
            "test_end_ms": test_end_ms,
        },
    }
