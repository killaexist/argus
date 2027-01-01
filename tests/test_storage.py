"""Тесты версионированных миграций SQLite."""

import shutil
import sqlite3
import tempfile
import unittest

from decimal import Decimal
from pathlib import Path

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
                    applied_versions(storage.connection), ["001_initial"]
                )
                loaded = storage.load("BTCUSDT", 5, 10)
                self.assertEqual(len(loaded), 1)
                self.assertEqual(loaded[0].close, Decimal("1.5"))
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


if __name__ == "__main__":
    unittest.main()
