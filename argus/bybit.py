"""Получение публичных рыночных данных Bybit (spot и linear)."""

import json
import re
import time

from decimal import Decimal
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from .domain import (
    Candle,
    FundingRate,
    OpenInterest,
    OrderBookUpdate,
    Ticker,
    Trade,
)


class BybitCollector:
    BASE_URL = "https://api.bybit.com"

    ALLOWED_CATEGORIES = {"spot", "linear"}

    ALLOWED_INTERVALS = {
        1, 3, 5, 15, 30, 60, 120, 240, 360, 720
    }

    OPEN_INTEREST_INTERVALS = {
        5: "5min",
        15: "15min",
        30: "30min",
        60: "1h",
        240: "4h",
        1440: "1d",
    }

    @staticmethod
    def _check_symbol(symbol: str) -> None:
        if not re.fullmatch(r"[A-Z0-9]{2,30}", symbol):
            raise ValueError("Некорректный символ")

    def _get(self, path: str, params: dict) -> dict:
        request = Request(
            f"{self.BASE_URL}{path}?{urlencode(params)}",
            headers={"User-Agent": "ARGUS-Core/0.7.0"},
        )

        payload = None

        for attempt in range(3):
            try:
                with urlopen(request, timeout=10) as response:
                    payload = json.load(response)
                break

            except HTTPError as error:
                if error.code != 429 and error.code < 500:
                    raise

                if attempt == 2:
                    raise

            except (URLError, TimeoutError):
                if attempt == 2:
                    raise

            time.sleep(2 ** attempt)

        if not isinstance(payload, dict):
            raise RuntimeError("Некорректный ответ Bybit")

        if payload.get("retCode") != 0:
            raise RuntimeError(
                f"Bybit: {payload.get('retMsg', 'Unknown error')}"
            )

        return payload

    def fetch(
        self,
        symbol: str,
        interval: int,
        limit: int,
        category: str = "spot",
    ) -> list[Candle]:

        self._check_symbol(symbol)

        if category not in self.ALLOWED_CATEGORIES:
            raise ValueError("Неподдерживаемая категория рынка")

        if interval not in self.ALLOWED_INTERVALS:
            raise ValueError("Неподдерживаемый интервал")

        if not 1 <= limit <= 999:
            raise ValueError("Количество свечей: от 1 до 999")

        payload = self._get("/v5/market/kline", {
            "category": category,
            "symbol": symbol,
            "interval": str(interval),
            "limit": limit + 1,
        })

        result = payload["result"]

        if result.get("symbol") != symbol:
            raise RuntimeError("Несовпадение инструмента")

        return self.parse_rows(
            rows=result["list"],
            symbol=symbol,
            interval=interval,
            server_time=int(payload["time"]),
            category=category,
        )[-limit:]

    def fetch_funding(
        self,
        symbol: str,
        limit: int = 30,
    ) -> list[FundingRate]:

        self._check_symbol(symbol)

        if not 1 <= limit <= 200:
            raise ValueError("Количество записей funding: от 1 до 200")

        payload = self._get("/v5/market/funding/history", {
            "category": "linear",
            "symbol": symbol,
            "limit": limit,
        })

        return self.parse_funding(
            payload["result"]["list"],
            symbol,
            received_at_ms=int(payload.get("time") or 0) or None,
        )

    def fetch_open_interest(
        self,
        symbol: str,
        interval: int,
        limit: int = 50,
    ) -> list[OpenInterest]:

        self._check_symbol(symbol)

        if not 1 <= limit <= 200:
            raise ValueError("Количество записей OI: от 1 до 200")

        interval_time = self.open_interest_interval(interval)

        payload = self._get("/v5/market/open-interest", {
            "category": "linear",
            "symbol": symbol,
            "intervalTime": interval_time,
            "limit": limit,
        })

        return self.parse_open_interest(
            payload["result"]["list"],
            symbol,
            interval_time,
            received_at_ms=int(payload.get("time") or 0) or None,
        )

    @classmethod
    def open_interest_interval(cls, interval: int) -> str:
        suitable = [
            minutes
            for minutes in cls.OPEN_INTEREST_INTERVALS
            if minutes <= interval
        ]

        return cls.OPEN_INTEREST_INTERVALS[max(suitable, default=5)]

    @staticmethod
    def parse_rows(
        rows: list,
        symbol: str,
        interval: int,
        server_time: int,
        category: str = "spot",
    ) -> list[Candle]:

        candles: dict[int, Candle] = {}
        interval_ms = interval * 60_000

        for row in rows:
            if len(row) < 7:
                raise ValueError("Неполная строка свечи")

            timestamp = int(row[0])

            # Незакрытые свечи исключаются.
            if timestamp + interval_ms > server_time:
                continue

            candle = Candle(
                symbol=symbol,
                interval=interval,
                timestamp_ms=timestamp,
                open=Decimal(row[1]),
                high=Decimal(row[2]),
                low=Decimal(row[3]),
                close=Decimal(row[4]),
                volume=Decimal(row[5]),
                turnover=Decimal(row[6]),
                category=category,
                received_at_ms=server_time,
            )

            candle.validate()

            if timestamp in candles:
                if candles[timestamp] != candle:
                    raise ValueError(
                        "Конфликтующие значения одной свечи"
                    )

            candles[timestamp] = candle

        return [
            candles[key] for key in sorted(candles)
        ]

    @staticmethod
    def parse_funding(
        rows: list,
        symbol: str,
        received_at_ms: int | None = None,
    ) -> list[FundingRate]:

        items = {}

        for row in rows:
            if row.get("symbol") != symbol:
                raise RuntimeError("Несовпадение инструмента")

            timestamp = int(row["fundingRateTimestamp"])
            item = FundingRate(
                symbol=symbol,
                timestamp_ms=timestamp,
                rate=Decimal(row["fundingRate"]),
                received_at_ms=(
                    timestamp if received_at_ms is None else received_at_ms
                ),
            )

            item.validate()
            items[item.timestamp_ms] = item

        return [items[key] for key in sorted(items)]

    @staticmethod
    def parse_open_interest(
        rows: list,
        symbol: str,
        interval_time: str,
        received_at_ms: int | None = None,
    ) -> list[OpenInterest]:

        items = {}

        for row in rows:
            timestamp = int(row["timestamp"])
            item = OpenInterest(
                symbol=symbol,
                interval=interval_time,
                timestamp_ms=timestamp,
                value=Decimal(row["openInterest"]),
                received_at_ms=(
                    timestamp if received_at_ms is None else received_at_ms
                ),
            )

            item.validate()
            items[item.timestamp_ms] = item

        return [items[key] for key in sorted(items)]

    @staticmethod
    def _optional_decimal(value) -> Decimal | None:
        if value in (None, ""):
            return None
        return Decimal(str(value))

    def fetch_recent_trades(
        self,
        symbol: str,
        limit: int = 1000,
    ) -> list[Trade]:

        self._check_symbol(symbol)

        if not 1 <= limit <= 1000:
            raise ValueError("Количество сделок: от 1 до 1000")

        payload = self._get("/v5/market/recent-trade", {
            "category": "spot",
            "symbol": symbol,
            "limit": limit,
        })
        received_at_ms = int(payload.get("time") or 0) or None

        return self.parse_recent_trades(
            payload["result"],
            symbol,
            received_at_ms=received_at_ms,
        )

    @staticmethod
    def parse_recent_trades(
        result: dict,
        symbol: str,
        received_at_ms: int | None = None,
    ) -> list[Trade]:

        if result.get("symbol") not in (None, symbol):
            raise RuntimeError("Несовпадение инструмента")

        items = {}

        for row in result.get("list") or []:
            row_symbol = row.get("symbol") or symbol

            if row_symbol != symbol:
                raise RuntimeError("Несовпадение инструмента")

            side = str(row.get("side", "")).lower()

            if side not in ("buy", "sell"):
                raise ValueError("Некорректная сторона сделки")

            timestamp = int(row["time"])
            item = Trade(
                symbol=symbol,
                trade_id=str(row["execId"]),
                side=side,
                price=Decimal(str(row["price"])),
                quantity=Decimal(str(row["size"])),
                timestamp_ms=timestamp,
                received_at_ms=(
                    timestamp if received_at_ms is None else received_at_ms
                ),
            )

            item.validate()
            items[item.trade_id] = item

        return sorted(
            items.values(), key=lambda entry: (entry.timestamp_ms, entry.trade_id)
        )

    def fetch_orderbook(
        self,
        symbol: str,
        limit: int = 50,
    ) -> OrderBookUpdate:

        self._check_symbol(symbol)

        if limit not in (1, 50, 200, 500):
            raise ValueError("Глубина стакана: 1, 50, 200 или 500")

        payload = self._get("/v5/market/orderbook", {
            "category": "spot",
            "symbol": symbol,
            "limit": limit,
        })
        result = payload["result"]
        received_at_ms = int(payload.get("time") or 0) or None
        timestamp = int(result.get("ts") or received_at_ms or 0)

        return self.parse_orderbook_update(
            result,
            symbol,
            timestamp,
            kind="snapshot",
            received_at_ms=received_at_ms,
        )

    @staticmethod
    def parse_orderbook_update(
        data: dict,
        symbol: str,
        timestamp_ms: int,
        kind: str = "snapshot",
        received_at_ms: int | None = None,
    ) -> OrderBookUpdate:

        if (data.get("s") or symbol) != symbol:
            raise RuntimeError("Несовпадение инструмента")

        def levels(rows) -> tuple:
            result = []

            for row in rows or []:
                if len(row) < 2:
                    raise ValueError("Неполный уровень стакана")

                result.append((Decimal(str(row[0])), Decimal(str(row[1]))))

            return tuple(result)

        item = OrderBookUpdate(
            symbol=symbol,
            timestamp_ms=timestamp_ms,
            update_id=int(data.get("u", 0)),
            kind=kind,
            bids=levels(data.get("b")),
            asks=levels(data.get("a")),
            received_at_ms=(
                timestamp_ms if received_at_ms is None else received_at_ms
            ),
        )
        item.validate()
        return item

    def fetch_ticker(self, symbol: str) -> Ticker:

        self._check_symbol(symbol)
        payload = self._get("/v5/market/tickers", {
            "category": "spot",
            "symbol": symbol,
        })
        rows = payload["result"].get("list") or []

        for row in rows:
            if row.get("symbol") == symbol:
                timestamp = int(payload.get("time") or 0)
                return self.parse_ticker(
                    row,
                    symbol,
                    timestamp,
                    received_at_ms=timestamp,
                )

        raise RuntimeError(f"Тикер не найден: {symbol}")

    @staticmethod
    def parse_ticker(
        row: dict,
        symbol: str,
        timestamp_ms: int,
        received_at_ms: int | None = None,
    ) -> Ticker:

        if (row.get("symbol") or symbol) != symbol:
            raise RuntimeError("Несовпадение инструмента")

        percent = Decimal(str(row.get("price24hPcnt") or "0")) * 100
        item = Ticker(
            symbol=symbol,
            timestamp_ms=timestamp_ms,
            last_price=Decimal(str(row["lastPrice"])),
            volume_24h=Decimal(str(row.get("volume24h") or "0")),
            turnover_24h=Decimal(str(row.get("turnover24h") or "0")),
            change_24h_percent=percent,
            bid_price=BybitCollector._optional_decimal(
                row.get("bid1Price")
            ),
            bid_size=BybitCollector._optional_decimal(row.get("bid1Size")),
            ask_price=BybitCollector._optional_decimal(
                row.get("ask1Price")
            ),
            ask_size=BybitCollector._optional_decimal(row.get("ask1Size")),
            high_24h=BybitCollector._optional_decimal(
                row.get("highPrice24h")
            ),
            low_24h=BybitCollector._optional_decimal(
                row.get("lowPrice24h")
            ),
            received_at_ms=(
                timestamp_ms if received_at_ms is None else received_at_ms
            ),
        )
        item.validate()
        return item
