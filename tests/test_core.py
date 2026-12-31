"""Автономные тесты без подключения к бирже."""

import tempfile
import unittest

from decimal import Decimal
from pathlib import Path

from argus.analytics import analyze
from argus.bybit import BybitCollector
from argus.domain import Candle
from argus.storage import SQLiteRepository


def make_candle(index: int) -> Candle:

    price = Decimal(100 + index)

    return Candle(
        symbol="TESTUSDT",
        interval=5,
        timestamp_ms=index * 300_000,
        open=price,
        high=price + 1,
        low=price - 1,
        close=price,
        volume=Decimal("10"),
        turnover=price * 10,
    )


class TestArgusCore(unittest.TestCase):

    def test_valid_candle(self):
        make_candle(1).validate()

    def test_invalid_candle(self):
        candle = Candle(
            "TESTUSDT",
            5,
            0,
            Decimal("100"),
            Decimal("90"),
            Decimal("80"),
            Decimal("100"),
            Decimal("1"),
            Decimal("100"),
        )

        with self.assertRaises(ValueError):
            candle.validate()

    def test_analytics(self):

        candles = [make_candle(i) for i in range(21)]

        result = analyze(candles)

        self.assertEqual(result["last_close"], "120")
        self.assertEqual(result["sma_20"], "110.5")
        self.assertEqual(result["relative_volume_20"], 1.0)
        self.assertEqual(result["signal"], "RESEARCH_ONLY")

    def test_incomplete_history(self):

        with self.assertRaises(ValueError):
            analyze([make_candle(1)])

    def test_gap_detection(self):

        candles = [make_candle(i) for i in range(22)]
        candles.pop(10)

        with self.assertRaises(ValueError):
            analyze(candles)

    def test_storage_deduplication(self):

        with tempfile.TemporaryDirectory() as directory:
            path = str(Path(directory) / "test.sqlite3")

            storage = SQLiteRepository(path)

            try:
                candles = [
                    make_candle(i) for i in range(25)
                ]

                storage.save(candles)
                storage.save(candles)

                loaded = storage.load(
                    "TESTUSDT", 5, 100
                )

                self.assertEqual(len(loaded), 25)
                self.assertEqual(loaded, candles)

            finally:
                storage.close()

    def test_open_candle_is_ignored(self):

        rows = [
            ["300000", "100", "101", "99", "100", "5", "500"],
            ["0", "100", "101", "99", "100", "5", "500"],
        ]

        candles = BybitCollector.parse_rows(
            rows=rows,
            symbol="TESTUSDT",
            interval=5,
            server_time=450000,
        )

        self.assertEqual(len(candles), 1)
        self.assertEqual(candles[0].timestamp_ms, 0)


if __name__ == "__main__":
    unittest.main()
