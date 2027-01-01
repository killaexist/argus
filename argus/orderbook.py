"""Локальный стакан: снимок + дельты, пересборка при новом снимке."""

from decimal import Decimal

from .domain import OrderBookUpdate


class OrderBookGap(Exception):
    pass


class OrderBook:

    def __init__(self) -> None:
        self.symbol = ""
        self.bids: dict[Decimal, Decimal] = {}
        self.asks: dict[Decimal, Decimal] = {}
        self.update_id = 0

    def apply(self, update: OrderBookUpdate) -> None:
        update.validate()

        if update.kind == "snapshot":
            self.symbol = update.symbol
            self.bids = {
                price: size for price, size in update.bids if size > 0
            }
            self.asks = {
                price: size for price, size in update.asks if size > 0
            }
            self.update_id = update.update_id
            return

        if update.symbol != self.symbol:
            raise OrderBookGap("Дельта без начального снимка")

        if update.update_id <= self.update_id:
            return

        if update.update_id != self.update_id + 1:
            raise OrderBookGap("Пропуск в дельтах стакана")

        self._apply_levels(self.bids, update.bids)
        self._apply_levels(self.asks, update.asks)
        self.update_id = update.update_id

    @staticmethod
    def _apply_levels(target: dict[Decimal, Decimal], levels) -> None:
        for price, size in levels:
            if size == 0:
                target.pop(price, None)
            else:
                target[price] = size

    def best_bid(self) -> tuple[Decimal, Decimal] | None:
        if not self.bids:
            return None
        price = max(self.bids)
        return price, self.bids[price]

    def best_ask(self) -> tuple[Decimal, Decimal] | None:
        if not self.asks:
            return None
        price = min(self.asks)
        return price, self.asks[price]

    def snapshot(self, limit: int = 50) -> dict:
        bids = sorted(self.bids.items(), reverse=True)[:limit]
        asks = sorted(self.asks.items())[:limit]
        return {
            "symbol": self.symbol,
            "update_id": self.update_id,
            "bids": bids,
            "asks": asks,
        }
