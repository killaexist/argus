"""Получение публичных спотовых свечей Bybit."""

import json
import re
import time

from decimal import Decimal
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from .domain import Candle


class BybitCollector:
    BASE_URL = "https://api.bybit.com/v5/market/kline"

    ALLOWED_INTERVALS = {
        1, 3, 5, 15, 30, 60, 120, 240, 360, 720
    }

    def fetch(
        self,
        symbol: str,
        interval: int,
        limit: int,
    ) -> list[Candle]:

        if not re.fullmatch(r"[A-Z0-9]{2,30}", symbol):
            raise ValueError("Некорректный символ")

        if interval not in self.ALLOWED_INTERVALS:
            raise ValueError("Неподдерживаемый интервал")

        if not 1 <= limit <= 999:
            raise ValueError("Количество свечей: от 1 до 999")

        params = urlencode({
            "category": "spot",
            "symbol": symbol,
            "interval": str(interval),
            "limit": limit + 1,
        })

        request = Request(
            f"{self.BASE_URL}?{params}",
            headers={"User-Agent": "ARGUS-Core/0.1.0"},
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

        result = payload["result"]

        if result.get("symbol") != symbol:
            raise RuntimeError("Несовпадение инструмента")

        server_time = int(payload["time"])

        return self.parse_rows(
            rows=result["list"],
            symbol=symbol,
            interval=interval,
            server_time=server_time,
        )[-limit:]

    @staticmethod
    def parse_rows(
        rows: list,
        symbol: str,
        interval: int,
        server_time: int,
    ) -> list[Candle]:

        candles = {}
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
