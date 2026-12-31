"""Тесты фьючерсных данных, миграции и конфигурации."""

import copy
import sqlite3
import tempfile
import unittest

from decimal import Decimal
from pathlib import Path

from argus.analytics import analyze, analyze_derivatives
from argus.bybit import BybitCollector
from argus.config import load_config, validate_config
from argus.domain import Candle, FundingRate, OpenInterest
from argus.storage import SQLiteRepository


BASE_CONFIG = {
    "markets": {"spot": ["BTCUSDT"], "linear": ["BTCUSDT"]},
    "candle_limit": 200,
    "trading_mode": "paper",
    "live_execution": False,
    "max_leverage": 1,
}


def make_candle(index: int, category: str = "spot") -> Candle:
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
        category=category,
    )


class TestConfig(unittest.TestCase):

    def test_valid(self):
        validate_config(copy.deepcopy(BASE_CONFIG))

    def test_project_config_is_valid(self):
        load_config("config/core.json")

    def test_leverage_rejected(self):
        config = copy.deepcopy(BASE_CONFIG)
        config["max_leverage"] = 3

        with self.assertRaises(RuntimeError):
            validate_config(config)

    def test_live_execution_rejected(self):
        config = copy.deepcopy(BASE_CONFIG)
        config["live_execution"] = True

        with self.assertRaises(RuntimeError):
            validate_config(config)

    def test_unknown_market_rejected(self):
        config = copy.deepcopy(BASE_CONFIG)
        config["markets"] = {"option": ["BTC"]}

        with self.assertRaises(ValueError):
            validate_config(config)


class TestBybitParsing(unittest.TestCase):

    def test_linear_candles(self):
        rows = [["0", "100", "101", "99", "100", "5", "500"]]

        candles = BybitCollector.parse_rows(
            rows, "BTCUSDT", 5, 300_000, category="linear"
        )

        self.assertEqual(candles[0].category, "linear")

    def test_funding(self):
        rows = [
            {"symbol": "BTCUSDT", "fundingRate": "0.0002",
             "fundingRateTimestamp": "2000"},
            {"symbol": "BTCUSDT", "fundingRate": "0.0001",
             "fundingRateTimestamp": "1000"},
        ]

        items = BybitCollector.parse_funding(rows, "BTCUSDT")

        self.assertEqual([i.timestamp_ms for i in items], [1000, 2000])

    def test_funding_symbol_mismatch(self):
        rows = [{"symbol": "ETHUSDT", "fundingRate": "0.0001",
                 "fundingRateTimestamp": "1000"}]

        with self.assertRaises(RuntimeError):
            BybitCollector.parse_funding(rows, "BTCUSDT")

    def test_open_interest(self):
        rows = [
            {"openInterest": "120", "timestamp": "600000"},
            {"openInterest": "100", "timestamp": "300000"},
        ]

        items = BybitCollector.parse_open_interest(rows, "BTCUSDT", "5min")

        self.assertEqual(items[-1].value, Decimal("120"))

    def test_open_interest_interval(self):
        self.assertEqual(BybitCollector.open_interest_interval(5), "5min")
        self.assertEqual(BybitCollector.open_interest_interval(120), "1h")
        self.assertEqual(BybitCollector.open_interest_interval(1), "5min")


class TestDerivativesAnalytics(unittest.TestCase):

    def test_metrics(self):
        funding = [
            FundingRate("BTCUSDT", 1, Decimal("0.0001")),
            FundingRate("BTCUSDT", 2, Decimal("0.0003")),
        ]
        oi = [
            OpenInterest("BTCUSDT", "5min", 1, Decimal("100")),
            OpenInterest("BTCUSDT", "5min", 2, Decimal("110")),
        ]

        result = analyze_derivatives(funding, oi)

        self.assertEqual(result["funding_rate_last"], "0.0003")
        self.assertEqual(Decimal(result["funding_rate_avg"]), Decimal("0.0002"))
        self.assertEqual(result["open_interest_change_percent"], 10.0)

    def test_empty(self):
        result = analyze_derivatives([], [])

        self.assertIsNone(result["funding_rate_last"])

    def test_mixed_categories_rejected(self):
        candles = [make_candle(i) for i in range(21)]
        candles[5] = make_candle(5, "linear")

        with self.assertRaises(ValueError):
            analyze(candles)


class TestStorage(unittest.TestCase):

    def test_categories_are_separated(self):
        with tempfile.TemporaryDirectory() as directory:
            storage = SQLiteRepository(str(Path(directory) / "db.sqlite3"))

            try:
                storage.save([make_candle(i, "spot") for i in range(3)])
                storage.save([make_candle(i, "linear") for i in range(5)])

                self.assertEqual(
                    len(storage.load("TESTUSDT", 5, 100, "spot")), 3
                )
                self.assertEqual(
                    len(storage.load("TESTUSDT", 5, 100, "linear")), 5
                )

            finally:
                storage.close()

    def test_funding_and_oi_roundtrip(self):
        with tempfile.TemporaryDirectory() as directory:
            storage = SQLiteRepository(str(Path(directory) / "db.sqlite3"))

            try:
                funding = [FundingRate("BTCUSDT", 1, Decimal("0.0001"))]
                oi = [OpenInterest("BTCUSDT", "5min", 1, Decimal("5"))]

                storage.save_funding(funding)
                storage.save_funding(funding)
                storage.save_open_interest(oi)

                self.assertEqual(storage.load_funding("BTCUSDT", 10), funding)
                self.assertEqual(
                    storage.load_open_interest("BTCUSDT", "5min", 10), oi
                )

            finally:
                storage.close()

    def test_migration_from_v1(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "db.sqlite3"

            connection = sqlite3.connect(path)
            connection.execute("""
                CREATE TABLE candles (
                    symbol TEXT NOT NULL,
                    interval INTEGER NOT NULL,
                    timestamp_ms INTEGER NOT NULL,
                    open TEXT NOT NULL,
                    high TEXT NOT NULL,
                    low TEXT NOT NULL,
                    close TEXT NOT NULL,
                    volume TEXT NOT NULL,
                    turnover TEXT NOT NULL,
                    PRIMARY KEY (symbol, interval, timestamp_ms)
                )
            """)
            connection.execute(
                "INSERT INTO candles VALUES "
                "('TESTUSDT', 5, 0, '100', '101', '99', '100', '10', '1000')"
            )
            connection.commit()
            connection.close()

            storage = SQLiteRepository(str(path))

            try:
                loaded = storage.load("TESTUSDT", 5, 10, "spot")

                self.assertEqual(len(loaded), 1)
                self.assertEqual(loaded[0].category, "spot")

            finally:
                storage.close()


if __name__ == "__main__":
    unittest.main()
