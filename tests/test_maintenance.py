"""Тесты логов, бэкапа, восстановления, ретенции, health и архива."""

import json
import tempfile
import unittest

from decimal import Decimal
from pathlib import Path

from argus.archive import export_history_archive, pyarrow_available
from argus.backup import backup_database, restore_backup, verify_backup
from argus.domain import (
    Candle,
    NewsItem,
    OrderBookUpdate,
    Ticker,
    Trade,
)
from argus.health import run_health_check
from argus.logs import configure_logging, log_event, mask_secrets
from argus.quality import build_acceptance_report
from argus.retention import purge_old_stream_data
from argus.storage import SQLiteRepository


BASE_MS = 1_700_000_000_000
STEP_MS = 5 * 60_000


def make_candle(timestamp_ms, close=100, symbol="BTCUSDT"):
    price = Decimal(str(close))
    return Candle(
        symbol=symbol,
        interval=5,
        timestamp_ms=timestamp_ms,
        open=price,
        high=price,
        low=price,
        close=price,
        volume=Decimal("1"),
        turnover=Decimal("100"),
    )


def make_trade(timestamp_ms, trade_id):
    return Trade(
        "BTCUSDT", trade_id, "buy", Decimal("100"), Decimal("1"),
        timestamp_ms,
    )


def make_ticker(timestamp_ms):
    return Ticker(
        symbol="BTCUSDT",
        timestamp_ms=timestamp_ms,
        last_price=Decimal("100"),
        volume_24h=Decimal("10"),
        turnover_24h=Decimal("1000"),
        change_24h_percent=Decimal("0"),
    )


def make_orderbook(timestamp_ms, update_id):
    return OrderBookUpdate(
        "BTCUSDT", timestamp_ms, update_id, "snapshot",
        ((Decimal("99"), Decimal("1")),),
        ((Decimal("101"), Decimal("1")),),
    )


class TestLogs(unittest.TestCase):

    def test_mask_secrets(self):
        text = (
            "FRED_API_KEY=abc123 api_key: xyz token=secret "
            "Authorization: Bearer tokenvalue password=pw"
        )
        masked = mask_secrets(text)
        for secret in ("abc123", "xyz", "secret", "tokenvalue", "pw"):
            self.assertNotIn(secret, masked)
        self.assertIn("FRED_API_KEY=***", masked)

    def test_json_log_masks_fields(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        path = Path(temp.name) / "argus.jsonl"
        logger = configure_logging(path, max_bytes=10000, backup_count=1)
        self.addCleanup(self._close_logger, logger)
        log_event(
            logger,
            "test_event",
            detail="api_key=secret1",
            api_secret="secret2",
            details={"Authorization": "Bearer secret3", "ok": "value"},
        )
        logger.warning("token=secret4", extra={"event": "warn_event"})

        lines = path.read_text(encoding="utf-8").strip().splitlines()
        line = lines[0]
        payload = json.loads(line)
        self.assertEqual(payload["event"], "test_event")
        self.assertEqual(payload["detail"], "api_key=***")
        self.assertEqual(payload["api_secret"], "***")
        self.assertEqual(payload["details"]["Authorization"], "***")
        self.assertEqual(payload["details"]["ok"], "value")
        joined = "\n".join(lines)
        for raw in ("secret1", "secret2", "secret3", "secret4"):
            self.assertNotIn(raw, joined)
        warn_payload = json.loads(lines[1])
        self.assertEqual(warn_payload["event"], "warn_event")
        self.assertEqual(warn_payload["message"], "token=***")

    @staticmethod
    def _close_logger(logger):
        for handler in list(logger.handlers):
            logger.removeHandler(handler)
            handler.close()


class TestBackup(unittest.TestCase):

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.db_path = self.root / "db.sqlite3"
        storage = SQLiteRepository(str(self.db_path))
        storage.save([make_candle(BASE_MS)])
        storage.save_news([
            NewsItem("sec", "News", "https://e/1", "", 100, 200)
        ])
        storage.close()

    def tearDown(self):
        self.temp.cleanup()

    def test_backup_verify_and_restore(self):
        result = backup_database(
            self.db_path, self.root / "backups", now_ms=1000
        )

        self.assertTrue(result["ok"])
        self.assertTrue(result["restore_ok"])
        self.assertEqual(result["integrity"], "ok")
        self.assertEqual(verify_backup(result["path"])["ok"], True)
        self.assertIn("candles", result["tables"])
        self.assertGreater(result["size_bytes"], 0)

        restored_path = self.root / "restored" / "argus.sqlite3"
        restored = restore_backup(result["path"], restored_path)
        self.assertTrue(restored["ok"])
        storage = SQLiteRepository(str(restored_path))
        try:
            self.assertEqual(len(storage.load("BTCUSDT", 5, 10)), 1)
            self.assertEqual(len(storage.load_news(10)), 1)
        finally:
            storage.close()

        self.assertTrue(verify_backup(result["path"])["ok"])
        with self.assertRaises(ValueError):
            restore_backup(result["path"], result["path"])

    def test_backup_keeps_latest_and_prunes(self):
        backup_dir = self.root / "backups"

        for moment in (1000, 2000, 3000):
            result = backup_database(
                self.db_path, backup_dir, now_ms=moment, keep=2
            )

        leftovers = sorted(backup_dir.glob("argus_*.sqlite3"))
        self.assertEqual(len(leftovers), 2)
        self.assertTrue(any(
            "19700101T000001" in item for item in result["pruned"]
        ))
        self.assertFalse((backup_dir / ".restore-check.sqlite3").exists())


class TestRetention(unittest.TestCase):

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.storage = SQLiteRepository(
            str(Path(self.temp.name) / "db.sqlite3")
        )

    def tearDown(self):
        self.storage.close()
        self.temp.cleanup()

    def test_purge_only_old_stream_rows(self):
        old = BASE_MS - 31 * 86_400_000
        recent = BASE_MS - 86_400_000
        self.storage.save_trades([
            make_trade(old, "old"), make_trade(recent, "recent"),
        ])
        self.storage.save_orderbook(make_orderbook(old, 1))
        self.storage.save_orderbook(make_orderbook(recent, 2))
        self.storage.save_tickers([
            make_ticker(old), make_ticker(recent),
        ])
        self.storage.save([make_candle(old)])
        self.storage.save_news([
            NewsItem("sec", "Old news", "https://e/1", "", old, old)
        ])

        result = purge_old_stream_data(
            self.storage, retention_days=30, now_ms=BASE_MS
        )

        self.assertEqual(result["total_deleted"], 3)
        self.assertEqual(result["deleted"], {
            "trades": 1,
            "orderbook_events": 1,
            "tickers": 1,
        })
        trades = self.storage.load_trades("BTCUSDT", 10)
        self.assertEqual([item.trade_id for item in trades], ["recent"])
        self.assertEqual(len(self.storage.load_orderbook_events(
            "BTCUSDT", 10
        )), 1)
        self.assertEqual(len(self.storage.load_tickers(
            "BTCUSDT", 10
        )), 1)
        self.assertEqual(len(self.storage.load(
            "BTCUSDT", 5, 10
        )), 1)
        self.assertEqual(self.storage.count_news(), 1)

    def test_zero_retention_disables_purge(self):
        old = BASE_MS - 100 * 86_400_000
        self.storage.save_trades([make_trade(old, "old")])
        result = purge_old_stream_data(
            self.storage, retention_days=0, now_ms=BASE_MS
        )
        self.assertEqual(result["total_deleted"], 0)
        self.assertEqual(len(self.storage.load_trades(
            "BTCUSDT", 10
        )), 1)


class TestHealth(unittest.TestCase):

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.db_path = self.root / "db.sqlite3"
        self.storage = SQLiteRepository(str(self.db_path))

    def tearDown(self):
        self.storage.close()
        self.temp.cleanup()

    def config(self, min_free_mb=1):
        return {
            "database": str(self.db_path),
            "markets": {"spot": ["BTCUSDT"]},
            "interval_minutes": 5,
            "timeframes": [],
            "candle_limit": 10,
            "quality": {
                "outlier_percent": 20.0,
                "stale_after_intervals": 3,
                "stream_stale_after_seconds": 120,
            },
            "news": {"feeds": []},
            "maintenance": {
                "min_free_mb": min_free_mb,
                "backup_directory": str(self.root / "backups"),
            },
        }

    def test_health_ok_with_fresh_data(self):
        now_ms = BASE_MS + 10 * STEP_MS
        self.storage.save([make_candle(now_ms - STEP_MS)])
        self.storage.save_trades([make_trade(now_ms, "t1")])
        self.storage.save_tickers([make_ticker(now_ms)])
        self.storage.save_orderbook(make_orderbook(now_ms, 1))

        report = run_health_check(
            self.storage, self.config(), now_ms=now_ms,
            db_path=self.db_path,
        )

        self.assertEqual(report["status"], "ok")
        self.assertTrue(report["database"]["ok"])
        self.assertTrue(report["disk"]["ok"])
        self.assertEqual(report["quality"]["stale"], 0)

    def test_health_degraded_without_data(self):
        report = run_health_check(
            self.storage, self.config(), now_ms=BASE_MS,
            db_path=self.db_path,
        )
        self.assertEqual(report["status"], "degraded")
        self.assertGreater(report["quality"]["stale"], 0)

    def test_health_error_on_low_disk(self):
        report = run_health_check(
            self.storage, self.config(min_free_mb=10**12),
            now_ms=BASE_MS, db_path=self.db_path,
            check_quality=False,
        )
        self.assertEqual(report["status"], "error")
        self.assertFalse(report["disk"]["ok"])

    def test_config_rejects_bad_maintenance(self):
        from argus.config import validate_config

        config = {
            "trading_mode": "paper",
            "live_execution": False,
            "max_leverage": 1,
            "markets": {"spot": ["BTCUSDT"]},
            "candle_limit": 200,
            "maintenance": {"stream_retention_days": -1},
        }

        with self.assertRaises(ValueError):
            validate_config(config)


class TestAcceptance(unittest.TestCase):

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.storage = SQLiteRepository(
            str(Path(self.temp.name) / "db.sqlite3")
        )
        self.base = 300_000 * 5_666_667
        self.now = self.base + 12 * STEP_MS
        self.config = {
            "markets": {"spot": ["BTCUSDT"]},
            "interval_minutes": 5,
            "timeframes": [],
            "candle_limit": 200,
        }

    def tearDown(self):
        self.storage.close()
        self.temp.cleanup()

    def fill(self):
        for index in range(12):
            self.storage.save([make_candle(self.base + index * STEP_MS)])
        stamp = self.now - STEP_MS
        self.storage.save_trades([make_trade(stamp, "t1")])
        self.storage.save_tickers([make_ticker(stamp)])
        self.storage.save_orderbook(make_orderbook(stamp, 1))

    def test_continuous_window_ok(self):
        self.fill()
        report = build_acceptance_report(
            self.storage, self.config, hours=1, now_ms=self.now
        )
        self.assertTrue(report["ok"])
        self.assertEqual(report["issues"], [])
        self.assertEqual(report["candles"][0]["rows"], 12)
        self.assertEqual(report["streams"]["trades"]["rows"], 1)

    def test_gap_detected(self):
        self.fill()
        self.storage.connection.execute(
            "DELETE FROM candles WHERE timestamp_ms = ?",
            (self.base + 3 * STEP_MS,),
        )
        self.storage.connection.commit()
        report = build_acceptance_report(
            self.storage, self.config, hours=1, now_ms=self.now
        )
        self.assertFalse(report["ok"])
        self.assertTrue(any(
            item["type"] == "gaps" for item in report["issues"]
        ))

    def test_missing_stream_detected(self):
        for index in range(12):
            self.storage.save([make_candle(self.base + index * STEP_MS)])
        report = build_acceptance_report(
            self.storage, self.config, hours=1, now_ms=self.now
        )
        self.assertFalse(report["ok"])
        self.assertTrue(any(
            item["scope"] == "stream" and item["type"] == "no_data"
            for item in report["issues"]
        ))


class TestArchive(unittest.TestCase):

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.storage = SQLiteRepository(str(self.root / "db.sqlite3"))

    def tearDown(self):
        self.storage.close()
        self.temp.cleanup()

    @unittest.skipUnless(pyarrow_available(), "pyarrow не установлен")
    def test_export_parquet(self):
        import pyarrow.parquet as pq

        self.storage.save([make_candle(BASE_MS, 101)])
        self.storage.save_news([
            NewsItem("sec", "News", "https://e/1", "s", 100, 200)
        ])
        self.storage.save_trades([make_trade(BASE_MS, "t1")])
        result = export_history_archive(
            self.storage,
            self.root / "archive",
            tables=["candles", "news", "trades", "funding_rates"],
        )

        self.assertEqual(result["rows"], 3)
        self.assertEqual(set(result["tables"]), {
            "candles", "news", "trades", "funding_rates",
        })
        candles = pq.read_table(
            self.root / "archive" / "candles.parquet"
        )
        self.assertEqual(candles.num_rows, 1)
        self.assertEqual(
            candles.column("close").to_pylist(), ["101"]
        )
        news = pq.read_table(self.root / "archive" / "news.parquet")
        self.assertEqual(news.column("title").to_pylist(), ["News"])
        trades = pq.read_table(
            self.root / "archive" / "trades.parquet"
        )
        self.assertEqual(trades.column("trade_id").to_pylist(), ["t1"])
        empty = pq.read_table(
            self.root / "archive" / "funding_rates.parquet"
        )
        self.assertEqual(empty.num_rows, 0)

    def test_export_rejects_unknown_table(self):
        if not pyarrow_available():
            self.skipTest("pyarrow не установлен")

        with self.assertRaises(ValueError):
            export_history_archive(
                self.storage, self.root / "archive",
                tables=["sqlite_master"],
            )

    def test_export_without_pyarrow_message(self):
        import builtins

        from unittest.mock import patch

        real_import = builtins.__import__

        def fake_import(name, *args, **kwargs):
            if name.startswith("pyarrow"):
                raise ImportError("no pyarrow")

            return real_import(name, *args, **kwargs)

        with patch("builtins.__import__", fake_import):
            with self.assertRaises(RuntimeError):
                export_history_archive(
                    self.storage, self.root / "archive"
                )


if __name__ == "__main__":
    unittest.main()
