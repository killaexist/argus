"""Микроструктура рынка: спред, дисбаланс стакана, CVD, проскальзывание."""

from decimal import Decimal

from .domain import Trade


def _text(value: Decimal) -> str:
    return format(value.normalize(), "f")


def spread(bid_price: Decimal, ask_price: Decimal) -> dict:
    if (
        not bid_price.is_finite()
        or not ask_price.is_finite()
        or bid_price <= 0
        or ask_price <= 0
    ):
        raise ValueError("Цены спреда должны быть положительными")

    if ask_price < bid_price:
        raise ValueError("Перекрёстный спред")

    absolute = ask_price - bid_price
    middle = (bid_price + ask_price) / Decimal(2)
    bps = absolute / middle * Decimal(10_000)
    return {
        "spread": _text(round(absolute, 8)),
        "spread_bps": round(float(bps), 4),
        "bid": str(bid_price),
        "ask": str(ask_price),
        "middle": _text(round(middle, 8)),
    }


def orderbook_imbalance(book, levels: int = 5) -> float:
    if levels <= 0:
        raise ValueError("Количество уровней должно быть положительным")

    bids = sorted(book.bids.items(), reverse=True)[:levels]
    asks = sorted(book.asks.items())[:levels]
    bid_volume = sum((size for _, size in bids), Decimal(0))
    ask_volume = sum((size for _, size in asks), Decimal(0))
    total = bid_volume + ask_volume

    if total <= 0:
        return 0.0

    return round(float((bid_volume - ask_volume) / total), 6)


def select_available_trades(
    trades: list[Trade], as_of_ms: int
) -> list[Trade]:
    return [
        trade for trade in trades
        if trade.available_at_ms <= as_of_ms
    ]


def cumulative_volume_delta(
    trades: list[Trade], as_of_ms: int | None = None
) -> Decimal:
    if as_of_ms is not None:
        trades = select_available_trades(trades, as_of_ms)

    result = Decimal(0)

    for trade in trades:
        trade.validate()
        if trade.side == "buy":
            result += trade.quantity
        elif trade.side == "sell":
            result -= trade.quantity
        else:
            raise ValueError("Неизвестная сторона сделки")

    return result


def cvd_features(
    trades: list[Trade], as_of_ms: int | None = None
) -> dict:
    if as_of_ms is not None:
        trades = select_available_trades(trades, as_of_ms)

    buy_volume = Decimal(0)
    sell_volume = Decimal(0)

    for trade in trades:
        trade.validate()
        if trade.side == "buy":
            buy_volume += trade.quantity
        else:
            sell_volume += trade.quantity

    return {
        "cvd": str(buy_volume - sell_volume),
        "buy_volume": str(buy_volume),
        "sell_volume": str(sell_volume),
        "trades": len(trades),
    }


def estimate_slippage(
    book,
    side: str,
    quantity: Decimal,
) -> dict:
    if side not in ("buy", "sell"):
        raise ValueError("Сторона должна быть buy или sell")

    if not quantity.is_finite() or quantity <= 0:
        raise ValueError("Количество должно быть положительным")

    if side == "buy":
        levels = sorted(book.asks.items())
    else:
        levels = sorted(book.bids.items(), reverse=True)

    if not levels:
        raise ValueError("Пустая сторона стакана")

    remaining = quantity
    cost = Decimal(0)

    for price, size in levels:
        if size <= 0 or price <= 0:
            continue

        taken = min(remaining, size)
        cost += price * taken
        remaining -= taken

        if remaining <= 0:
            break

    if remaining > 0:
        raise ValueError("Недостаточно ликвидности в стакане")

    best_price = levels[0][0]
    average = cost / quantity

    if side == "buy":
        adverse = (average - best_price) / best_price * Decimal(10_000)
    else:
        adverse = (best_price - average) / best_price * Decimal(10_000)

    return {
        "side": side,
        "quantity": str(quantity),
        "average_price": _text(round(average, 8)),
        "best_price": str(best_price),
        "slippage_bps": round(float(adverse), 4),
    }


def build_microstructure(
    trades: list[Trade] | None = None,
    book=None,
    bid_price: Decimal | None = None,
    ask_price: Decimal | None = None,
    side: str = "buy",
    quantity: Decimal | None = None,
    levels: int = 5,
    as_of_ms: int | None = None,
) -> dict:
    result: dict = {}

    if trades is not None:
        result.update(cvd_features(trades, as_of_ms=as_of_ms))

    if book is not None:
        result["orderbook_imbalance"] = orderbook_imbalance(
            book, levels=levels
        )
        best_bid = book.best_bid()
        best_ask = book.best_ask()

        if best_bid and best_ask:
            result["spread"] = spread(best_bid[0], best_ask[0])

            if quantity is not None:
                result["slippage"] = estimate_slippage(
                    book, side, quantity
                )

    if bid_price is not None and ask_price is not None:
        result["spread"] = spread(bid_price, ask_price)

    return result
