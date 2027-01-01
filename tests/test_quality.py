"""Тесты проверки качества данных, источников и кластеров новостей."""

import json
import tempfile
import unittest

from decimal import Decimal
from pathlib import Path

from argus.domain import (
    Candle,
    NewsItem,
    OrderBookUpdate,
    Ticker,
    Trade,
)
from argus.external import ExternalCollector
from argus.quality import (
    build_quality_report,
    cluster_news,
    find_candle_gaps,
    find_gaps,
    find_price_outliers,
    freshness,
    normalize_title,
    source_profile,
)
from argus.reports import export_report
from argus.storage import SQLiteRepository


BASE_MS = 1_700_000_000_000
STEP_MS = 5 * 60_000


def make_candle(timestamp_ms, close, symbol="BTCUSDT", interval=5):
    price = Decimal(str(close))
    return Candle(
        symbol=symbol,
        interval=interval,
        timestamp_ms=timestamp_ms,
        open=price,
        high=price,
        low=price,
        close=price,
        volume=Decimal("1"),
        turnover=Decimal("100"),
    )


class TestQualityFunctions(unittest.TestCase):

    def test_source_profiles(self):
        self.assertEqual(
            source_profile("sec"), ("regulator", "high", True)
        )
        self.assertEqual(
            source_profile("bybit-announcements"),
            ("exchange", "high", True),
        )
        self.assertEqual(
            source_profile("unknown-source"), ("unknown", "low", False)
        )

    def test_normalize_title(self):
        self.assertEqual(
            normalize_title("  Bitcoin: RALLY — Ё-new!!  "),
            "bitcoin rally е new",
        )
        self.assertEqual(
            normalize_title("Bitcoin rally"),
            normalize_title("bitcoin: rally!"),
        )

    def test_find_gaps(self):
        self.assertEqual(find_gaps([], STEP_MS), [])
        self.assertEqual(
            find_gaps([BASE_MS, BASE_MS + STEP_MS], STEP_MS), []
        )
        gaps = find_gaps(
            [BASE_MS, BASE_MS + STEP_MS, BASE_MS + 3 * STEP_MS],
            STEP_MS,
        )
        self.assertEqual(len(gaps), 1)
        self.assertEqual(gaps[0]["missing"], 1)
        self.assertEqual(gaps[0]["from_ms"], BASE_MS + 2 * STEP_MS)
        self.assertEqual(gaps[0]["to_ms"], BASE_MS + 2 * STEP_MS)

    def test_candle_gaps_and_outliers(self):
        candles = [
            make_candle(BASE_MS, 100),
            make_candle(BASE_MS + STEP_MS, 101),
            make_candle(BASE_MS + 3 * STEP_MS, 150),
        ]

        gaps = find_candle_gaps(candles, 5)
        self.assertEqual(len(gaps), 1)

        outliers = find_price_outliers(candles, threshold_percent=20.0)
        self.assertEqual(len(outliers), 1)
        self.assertEqual(outliers[0]["timestamp_ms"],
                         BASE_MS + 3 * STEP_MS)
        self.assertEqual(outliers[0]["change_percent"], 48.5149)

    def test_freshness(self):
        status = freshness(BASE_MS, BASE_MS + 5000, 10_000)
        self.assertFalse(status["stale"])
        self.assertEqual(status["age_ms"], 5000)

        status = freshness(BASE_MS, BASE_MS + 20_000, 10_000)
        self.assertTrue(status["stale"])

        self.assertTrue(freshness(None, BASE_MS, 10_000)["stale"])

    def test_cluster_news_collapses_reprints(self):
        items = [
            NewsItem(
                "sec", "Bitcoin ETF: decision!", "https://sec/1", "", 100, 200,
                source_type="regulator", source_reliability="high",
                verified=True,
            ),
            NewsItem(
                "media-a", "Bitcoin ETF decision", "https://a/1", "", 150, 200,
                source_type="media", source_reliability="medium",
            ),
            NewsItem(
                "media-b", "Bitcoin ETF — DECISION", "https://b/1", "", 160, 200,
                source_type="media", source_reliability="medium",
            ),
            NewsItem("media-a", "Other story", "https://a/2", "", 170, 200),
        ]

        clusters = cluster_news(items)

        self.assertEqual(len(clusters), 2)
        main = next(
            item for item in clusters
            if item["article_count"] == 3
        )
        self.assertEqual(main["source_count"], 3)
        self.assertEqual(main["confirmation_count"], 1)
        self.assertTrue(main["verified"])
        self.assertEqual(main["first_published_at_ms"], 100)
        self.assertEqual(main["last_published_at_ms"], 160)

    def test_external_sources_tagged(self):
        xml = (
            "<rss><channel><item>"
            "<title>Statement</title><link>https://sec/1</link>"
            "<pubDate>Mon, 01 Jan 2024 00:00:00 GMT</pubDate>"
            "</item></channel></rss>"
        )
        official = ExternalCollector.parse_rss(xml, "sec", 10, 1000)[0]
        media = ExternalCollector.parse_rss(xml, "test", 10, 1000)[0]

        self.assertEqual(official.source_type, "regulator")
        self.assertEqual(official.source_reliability, "high")
        self.assertTrue(official.verified)
        self.assertEqual(media.source_type, "unknown")
        self.assertEqual(media.source_reliability, "low")
        self.assertFalse(media.verified)

        announcements = ExternalCollector.parse_bybit_announcements(
            {
                "retCode": 0,
                "result": {"list": [{
                    "title": "Listing",
                    "url": "https://bybit/1",
                    "publishTime": 1000,
                }]},
            },
            "bybit-announcements",
            10,
            2000,
        )[0]
        self.assertEqual(announcements.source_type, "exchange")
        self.assertTrue(announcements.verified)


class TestQualityReport(unittest.TestCase):

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.storage = SQLiteRepository(
            str(Path(self.temp.name) / "db.sqlite3")
        )

    def tearDown(self):
        self.storage.close()
        self.temp.cleanup()

    def config(self):
        return {
            "markets": {"spot": ["BTCUSDT"]},
            "interval_minutes": 5,
            "timeframes": [15],
            "candle_limit": 10,
            "quality": {
                "outlier_percent": 20.0,
                "stale_after_intervals": 3,
                "stream_stale_after_seconds": 120,
            },
            "news": {
                "feeds": [{
                    "source": "sec",
                    "url": "https://www.sec.gov/news/pressreleases.rss",
                }],
                "bybit_announcements": {
                    "enabled": True,
                    "source": "bybit-announcements",
                },
            },
            "macro": {"enabled": True},
        }

    def test_news_storage_metadata_and_clusters(self):
        self.storage.save_news([
            NewsItem(
                "sec", "ETF decision", "https://sec/1", "", 100, 200,
                source_type="regulator", source_reliability="high",
                verified=True,
            ),
            NewsItem(
                "media-a", "ETF decision!", "https://a/1", "", 150, 200,
                source_type="media",
                source_reliability="medium",
            ),
            NewsItem("media-a", "Another story", "https://a/2", "", 160, 200),
        ])

        self.assertEqual(self.storage.count_news(), 3)
        self.assertEqual(self.storage.count_news_clusters(), 2)
        clusters = self.storage.load_news_clusters()
        collapsed = next(
            item for item in clusters if item["article_count"] == 2
        )
        self.assertEqual(collapsed["confirmation_count"], 1)
        self.assertEqual(collapsed["sources"], ["media-a", "sec"])
        self.assertTrue(collapsed["verified"])
        loaded = {item.source: item for item in self.storage.load_news(10)}
        self.assertEqual(loaded["sec"].source_type, "regulator")
        self.assertTrue(loaded["sec"].verified)
        self.assertFalse(loaded["media-a"].verified)

    def test_report_detects_gap_outlier_staleness(self):
        candles = [
            make_candle(BASE_MS, 100),
            make_candle(BASE_MS + STEP_MS, 101),
            make_candle(BASE_MS + 3 * STEP_MS, 150),
        ]
        self.storage.save(candles)
        self.storage.save_trades([
            Trade(
                "BTCUSDT", "t1", "buy", Decimal("101"), Decimal("1"),
                BASE_MS + 3 * STEP_MS + STEP_MS,
            )
        ])
        self.storage.save_tickers([
            Ticker(
                symbol="BTCUSDT",
                timestamp_ms=BASE_MS + 3 * STEP_MS + STEP_MS,
                last_price=Decimal("150"),
                volume_24h=Decimal("10"),
                turnover_24h=Decimal("1500"),
                change_24h_percent=Decimal("0.1"),
                bid_price=Decimal("149"),
                bid_size=Decimal("1"),
                ask_price=Decimal("151"),
                ask_size=Decimal("1"),
                high_24h=Decimal("150"),
                low_24h=Decimal("100"),
            )
        ])
        self.storage.save_orderbook(OrderBookUpdate(
            "BTCUSDT", BASE_MS + 3 * STEP_MS + STEP_MS,
            1, "snapshot", ((Decimal("149"), Decimal("1")),),
            ((Decimal("151"), Decimal("1")),),
        ))
        self.storage.save_news([
            NewsItem(
                "sec", "ETF decision", "https://sec/1", "", 100, 200,
                source_type="regulator", source_reliability="high",
                verified=True,
            ),
            NewsItem(
                "media-a", "ETF decision!", "https://a/1", "", 150, 200,
                source_type="media",
                source_reliability="medium",
            ),
        ])
        last_close = BASE_MS + 3 * STEP_MS + STEP_MS
        report = build_quality_report(
            self.storage, self.config(), last_close + 1000
        )

        self.assertGreaterEqual(len(report["gaps"]), 1)
        self.assertGreaterEqual(len(report["outliers"]), 1)
        self.assertFalse(
            any(
                item.get("category") == "stream"
                and item.get("source") == "trades"
                for item in report["stale"]
            )
        )
        self.assertEqual(report["news"]["articles"], 2)
        self.assertEqual(report["news"]["clusters"], 1)
        self.assertEqual(report["news"]["reprints_collapsed"], 1)
        self.assertEqual(report["news"]["verified_articles"], 1)
        source_names = {
            item["source"] for item in report["sources"]
        }
        self.assertEqual(
            source_names, {"sec", "bybit-announcements", "fred"}
        )

        stale_report = build_quality_report(
            self.storage,
            self.config(),
            last_close + 10 * STEP_MS,
        )
        self.assertTrue(any(
            item.get("category") == "stream"
            and item.get("source") == "trades"
            for item in stale_report["stale"]
        ))
        self.assertTrue(any(
            item.get("source") == "orderbook"
            for item in stale_report["stale"]
        ))

        with tempfile.TemporaryDirectory() as directory:
            json_file, md_file = export_report(
                [], [], directory, quality=report
            )
            payload = json.loads(json_file.read_text(encoding="utf-8"))
            markdown = md_file.read_text(encoding="utf-8")

        self.assertIn("news", payload["quality"])
        self.assertIn("## Качество данных", markdown)

    def test_report_marks_missing_candles(self):
        report = build_quality_report(
            self.storage, self.config(), BASE_MS
        )
        self.assertTrue(any(
            item.get("reason") == "no_data"
            for item in report["stale"]
        ))

    def test_config_rejects_bad_quality(self):
        from argus.config import validate_config

        config = {
            "trading_mode": "paper",
            "live_execution": False,
            "max_leverage": 1,
            "markets": {"spot": ["BTCUSDT"]},
            "candle_limit": 200,
            "quality": {"outlier_percent": 0},
        }

        with self.assertRaises(ValueError):
            validate_config(config)


if __name__ == "__main__":
    unittest.main()
