"""Тесты версионированных миграций SQLite."""

import shutil
import sqlite3
import tempfile
import unittest

from decimal import Decimal
from pathlib import Path

from argus.domain import (
    Candle,
    CurrencyRate,
    FundingRate,
    MarketIndex,
    NewsItem,
    OpenInterest,
)
from argus.migrations import MIGRATIONS_DIR, apply_migrations
from argus.storage import SQLiteRepository


EXPECTED_TABLES = {
    "candles",
    "funding_rates",
    "open_interest",
    "news",
    "currency_rates",
    "market_indices",
    "paper_account",
    "paper_positions",
    "trades",
    "orderbook_events",
    "tickers",
    "macro_vintages",
    "news_clusters",
    "experiments",
    "challenger_proposals",
    "strategy_state",
    "trade_decisions",
    "risk_checks",
    "order_intents",
    "executions",
    "kill_switch",
    "audit_log",
    "agent_reports",
    "llm_usage",
    "data_snapshots",
    "model_versions",
    "schema_migrations",
}


def table_names(connection: sqlite3.Connection) -> set[str]:
    return {
        row[0]
        for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        )
        if not row[0].startswith("sqlite_")
    }


def applied_versions(connection: sqlite3.Connection) -> list[str]:
    return [
        row[0]
        for row in connection.execute(
            "SELECT version FROM schema_migrations ORDER BY version"
        )
    ]


class TestMigrations(unittest.TestCase):

    def test_fresh_database_applies_all_migrations(self):
        with tempfile.TemporaryDirectory() as directory:
            storage = SQLiteRepository(str(Path(directory) / "db.sqlite3"))

            try:
                self.assertEqual(
                    table_names(storage.connection), EXPECTED_TABLES
                )
                self.assertEqual(
                    applied_versions(storage.connection),
                    [path.stem for path in sorted(MIGRATIONS_DIR.glob("*.sql"))],
                )
            finally:
                storage.close()

    def test_reopening_is_idempotent(self):
        with tempfile.TemporaryDirectory() as directory:
            path = str(Path(directory) / "db.sqlite3")
            first = SQLiteRepository(path)
            versions = applied_versions(first.connection)
            first.close()

            second = SQLiteRepository(path)

            try:
                self.assertEqual(
                    applied_versions(second.connection), versions
                )
                self.assertEqual(
                    apply_migrations(second.connection), []
                )
            finally:
                second.close()

    def test_legacy_database_with_current_schema_is_stamped(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "db.sqlite3"
            connection = sqlite3.connect(path)
            script = (MIGRATIONS_DIR / "001_initial.sql").read_text(
                encoding="utf-8"
            )
            connection.executescript(script)
            connection.execute(
                "INSERT INTO candles VALUES "
                "('spot', 'BTCUSDT', 5, 0, '1', '2', '0.5', '1.5', '10', '15')"
            )
            connection.commit()
            connection.close()

            storage = SQLiteRepository(str(path))

            try:
                self.assertEqual(
                    applied_versions(storage.connection),
                    ["001_initial", "002_record_timestamps",
                     "003_market_streams", "004_macro_vintages",
                     "005_quality_and_news_clusters",
                     "006_experiments_and_champion",
                     "007_decision_engine",
                     "008_order_intents",
                     "009_kill_switch",
                     "010_agents",
                     "011_memory"],
                )
                loaded = storage.load("BTCUSDT", 5, 10)
                self.assertEqual(len(loaded), 1)
                self.assertEqual(loaded[0].close, Decimal("1.5"))
                self.assertEqual(loaded[0].occurred_at_ms, 0)
                self.assertEqual(
                    loaded[0].published_at_ms, 5 * 60_000
                )
                self.assertEqual(
                    loaded[0].received_at_ms, 5 * 60_000
                )
                self.assertEqual(
                    loaded[0].available_at_ms, 5 * 60_000
                )
            finally:
                storage.close()

    def test_new_migration_applies_once_and_rolls_back_on_error(self):
        with tempfile.TemporaryDirectory() as directory:
            migrations = Path(directory) / "migrations"
            migrations.mkdir()
            shutil.copy(
                MIGRATIONS_DIR / "001_initial.sql",
                migrations / "001_initial.sql",
            )
            (migrations / "002_extra.sql").write_text(
                "CREATE TABLE extra_data (id INTEGER PRIMARY KEY);\n",
                encoding="utf-8",
            )
            path = str(Path(directory) / "db.sqlite3")

            storage = SQLiteRepository(path, migrations_dir=migrations)

            try:
                self.assertEqual(
                    applied_versions(storage.connection),
                    ["001_initial", "002_extra"],
                )
                self.assertIn("extra_data", table_names(storage.connection))
            finally:
                storage.close()

            (migrations / "003_broken.sql").write_text(
                "CREATE TABLE half_done (id INTEGER);\n"
                "THIS IS NOT SQL;\n",
                encoding="utf-8",
            )
            with self.assertRaises(sqlite3.Error):
                SQLiteRepository(path, migrations_dir=migrations)

            (migrations / "003_broken.sql").unlink()
            storage = SQLiteRepository(path, migrations_dir=migrations)

            try:
                self.assertEqual(
                    applied_versions(storage.connection),
                    ["001_initial", "002_extra"],
                )
                self.assertNotIn(
                    "half_done", table_names(storage.connection)
                )
            finally:
                storage.close()

    def test_interrupted_legacy_upgrade_keeps_candles(self):
        with tempfile.TemporaryDirectory() as directory:
            path = str(Path(directory) / "db.sqlite3")
            connection = sqlite3.connect(path)
            connection.execute(
                "CREATE TABLE candles (symbol TEXT, interval INTEGER, "
                "timestamp_ms INTEGER, open TEXT, high TEXT, low TEXT, "
                "close TEXT, volume TEXT, turnover TEXT)"
            )
            connection.execute(
                "INSERT INTO candles VALUES "
                "('BTCUSDT', 5, 0, '1', '2', '0.5', '1.5', '10', '15')"
            )
            connection.commit()
            connection.close()
            broken = Path(directory) / "migrations"
            broken.mkdir()
            (broken / "001_broken.sql").write_text(
                "THIS IS NOT SQL;\n", encoding="utf-8"
            )

            with self.assertRaises(sqlite3.Error):
                SQLiteRepository(path, migrations_dir=broken)

            storage = SQLiteRepository(path)

            try:
                self.assertEqual(len(storage.load("BTCUSDT", 5, 10)), 1)
                self.assertNotIn(
                    "candles_v1", table_names(storage.connection)
                )
            finally:
                storage.close()


class TestRecordTimestamps(unittest.TestCase):

    def test_all_records_roundtrip_four_timestamps(self):
        with tempfile.TemporaryDirectory() as directory:
            storage = SQLiteRepository(str(Path(directory) / "db.sqlite3"))

            try:
                candle = Candle(
                    "BTCUSDT", 5, 10_000, Decimal("1"), Decimal("2"),
                    Decimal("0.5"), Decimal("1.5"), Decimal("10"),
                    Decimal("15"),
                    occurred_at_ms=10_000,
                    published_at_ms=310_000,
                    received_at_ms=320_000,
                    available_at_ms=310_000,
                )
                funding = FundingRate(
                    "BTCUSDT", 20_000, Decimal("0.0001"), 20_000,
                    20_000, 30_000, 20_000,
                )
                oi = OpenInterest(
                    "BTCUSDT", "5min", 40_000, Decimal("5"),
                    40_000, 40_000, 45_000, 40_000,
                )
                news = NewsItem(
                    "test", "Title", "https://example.com", "Summary",
                    50_000, 60_000, 50_000, 60_000, 60_000,
                )
                rate = CurrencyRate(
                    "USD", "EUR", Decimal("1.1"), "test", 70_000,
                    70_000, 70_000, 80_000, 70_000,
                )
                index = MarketIndex(
                    "TEST", "Index", Decimal("100"), 1.0, "test",
                    "2024-01-01", 90_000, 90_000, 90_000, 95_000, 90_000,
                )

                storage.save([candle])
                storage.save_funding([funding])
                storage.save_open_interest([oi])
                storage.save_news([news])
                storage.save_currency_rates([rate])
                storage.save_market_indices([index])

                self.assertEqual(storage.load("BTCUSDT", 5, 10), [candle])
                self.assertEqual(
                    storage.load_funding("BTCUSDT", 10), [funding]
                )
                self.assertEqual(
                    storage.load_open_interest("BTCUSDT", "5min", 10), [oi]
                )
                self.assertEqual(storage.load_news(10), [news])
                self.assertEqual(
                    storage.load_currency_rates("USD"), [rate]
                )
                self.assertEqual(storage.load_market_indices(), [index])
            finally:
                storage.close()

    def test_002_migration_fills_existing_rows(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "db.sqlite3"
            migrations = Path(directory) / "migrations"
            migrations.mkdir()
            shutil.copy(
                MIGRATIONS_DIR / "001_initial.sql",
                migrations / "001_initial.sql",
            )
            connection = sqlite3.connect(path)
            connection.executescript(
                (migrations / "001_initial.sql").read_text(encoding="utf-8")
            )
            connection.execute(
                "INSERT INTO candles (category, symbol, interval, "
                "timestamp_ms, open, high, low, close, volume, turnover) "
                "VALUES ('spot', 'BTCUSDT', 5, 10000, '1', '2', '0.5', "
                "'1.5', '10', '15')"
            )
            connection.execute(
                "INSERT INTO news (source, title, link, summary, "
                "published_at_ms, fetched_at_ms) "
                "VALUES ('test', 'T', 'l', 's', 1000, 2000)"
            )
            connection.commit()
            connection.close()

            migrated = SQLiteRepository(str(path))

            try:
                candle = migrated.load("BTCUSDT", 5, 10)[0]
                news = migrated.load_news(10)[0]

                self.assertEqual(candle.occurred_at_ms, 10_000)
                self.assertEqual(candle.published_at_ms, 310_000)
                self.assertEqual(candle.received_at_ms, 310_000)
                self.assertEqual(candle.available_at_ms, 310_000)
                self.assertEqual(news.occurred_at_ms, 1_000)
                self.assertEqual(news.received_at_ms, 2_000)
                self.assertEqual(news.available_at_ms, 2_000)
            finally:
                migrated.close()


if __name__ == "__main__":
    unittest.main()
