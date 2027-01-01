"""Тесты внешних данных, хранилища и отчётов."""

import json
import tempfile
import unittest

from decimal import Decimal
from pathlib import Path

from argus.domain import CurrencyRate, MarketIndex, NewsItem
from argus.external import ExternalCollector
from argus.reports import export_report
from argus.storage import SQLiteRepository


RSS_SAMPLE = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel><title>Test</title>
<item>
  <title>Bitcoin &amp; Ethereum rally</title>
  <link>https://example.com/1</link>
  <description>&lt;p&gt;Market &lt;b&gt;moves&lt;/b&gt; up.&lt;/p&gt;</description>
  <pubDate>Wed, 30 Dec 2026 10:00:00 +0000</pubDate>
</item>
<item>
  <title>Second news</title>
  <link>https://example.com/2</link>
  <description>Short summary</description>
  <pubDate>Wed, 30 Dec 2026 11:00:00 +0000</pubDate>
</item>
</channel></rss>
"""

CNBC_SAMPLE = {
    "FormattedQuoteResult": {
        "FormattedQuote": [{
            "altSymbol": ".SPX",
            "name": "S&P 500 Index",
            "last": "7,331.44",
            "change_pct": "-0.84%",
            "last_time": "2026-12-30",
        }]
    }
}

FX_SAMPLE = {
    "result": "success",
    "time_last_update_unix": 1798675351,
    "rates": {"EUR": 0.943107, "RUB": 82.60127},
}


class TestExternalParsing(unittest.TestCase):

    def test_rss(self):
        items = ExternalCollector.parse_rss(
            RSS_SAMPLE,
            "test",
            limit=10,
            fetched_at_ms=1000,
        )

        self.assertEqual(len(items), 2)
        self.assertEqual(items[0].title, "Bitcoin & Ethereum rally")
        self.assertEqual(items[0].summary, "Market moves up.")
        self.assertEqual(items[0].fetched_at_ms, 1000)
        self.assertGreater(items[0].published_at_ms, 1000)

    def test_rss_limit(self):
        items = ExternalCollector.parse_rss(
            RSS_SAMPLE, "test", 1, 1000
        )

        self.assertEqual(len(items), 1)

    def test_rss_invalid(self):
        with self.assertRaises(RuntimeError):
            ExternalCollector.parse_rss("<rss>", "test", 10, 1000)

    def test_cnbc(self):
        item = ExternalCollector.parse_cnbc(
            CNBC_SAMPLE, ".SPX", 1000
        )

        self.assertEqual(item.price, Decimal("7331.44"))
        self.assertEqual(item.change_percent, -0.84)
        self.assertEqual(item.as_of, "2026-12-30")
        self.assertEqual(item.name, "S&P 500 Index")

    def test_currencies(self):
        items = ExternalCollector.parse_currencies(
            FX_SAMPLE, "USD", ["EUR", "RUB"]
        )

        self.assertEqual(len(items), 2)
        self.assertEqual(items[0].quote, "EUR")
        self.assertEqual(items[1].rate, Decimal("82.60127"))
        self.assertEqual(
            items[0].timestamp_ms, 1798675351000
        )

    def test_currencies_missing(self):
        with self.assertRaises(ValueError):
            ExternalCollector.parse_currencies(
                FX_SAMPLE, "USD", ["GBP"]
            )

    def test_currencies_error_result(self):
        with self.assertRaises(RuntimeError):
            ExternalCollector.parse_currencies(
                {"result": "error", "error-type": "invalid"}, "USD", ["EUR"]
            )


class TestExternalStorage(unittest.TestCase):

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.storage = SQLiteRepository(
            str(Path(self.temp.name) / "db.sqlite3")
        )

    def tearDown(self):
        self.storage.close()
        self.temp.cleanup()

    def test_news_deduplication_and_order(self):
        first = NewsItem("src", "Old", "https://e/1", "", 100, 200)
        second = NewsItem("src", "New", "https://e/2", "", 300, 200)

        self.storage.save_news([first, second])
        self.storage.save_news([first, second])

        loaded = self.storage.load_news(10)

        self.assertEqual(len(loaded), 2)
        self.assertEqual(loaded[0].title, "New")
        self.assertEqual(self.storage.count_news(), 2)

    def test_currency_latest(self):
        old = CurrencyRate(
            "USD", "EUR", Decimal("0.9"), "fx", 1000
        )
        new = CurrencyRate(
            "USD", "EUR", Decimal("0.95"), "fx", 2000
        )

        self.storage.save_currency_rates([old, new])

        loaded = self.storage.load_currency_rates("USD")

        self.assertEqual(len(loaded), 1)
        self.assertEqual(loaded[0].rate, Decimal("0.95"))
        self.assertEqual(loaded[0].timestamp_ms, 2000)

    def test_indices_latest(self):
        old = MarketIndex(
            ".SPX", "S&P 500", Decimal("7000"), -1.0,
            "cnbc", "2026-12-29", 1000,
        )
        new = MarketIndex(
            ".SPX", "S&P 500", Decimal("7331.44"), -0.84,
            "cnbc", "2026-12-30", 2000,
        )

        self.storage.save_market_indices([old, new])

        loaded = self.storage.load_market_indices()

        self.assertEqual(len(loaded), 1)
        self.assertEqual(loaded[0].price, Decimal("7331.44"))
        self.assertEqual(loaded[0].change_percent, -0.84)


class TestReports(unittest.TestCase):

    def test_external_sections(self):
        external = {
            "news": [NewsItem(
                "src", "Title | test", "https://e/1", "Summary", 1000, 2000
            )],
            "currencies": [CurrencyRate(
                "USD", "EUR", Decimal("0.9"), "fx", 1000
            )],
            "indices": [MarketIndex(
                ".SPX", "S&P 500", Decimal("7000"), -0.5,
                "cnbc", "2026-12-30", 1000,
            )],
        }

        with tempfile.TemporaryDirectory() as directory:
            json_file, md_file = export_report(
                [], [], directory, external=external
            )

            payload = json.loads(json_file.read_text(encoding="utf-8"))
            markdown = md_file.read_text(encoding="utf-8")

        self.assertEqual(payload["external"]["news"][0]["title"],
                         "Title | test")
        self.assertEqual(payload["external"]["currencies"][0]["rate"], "0.9")
        self.assertEqual(payload["external"]["indices"][0]["symbol"], ".SPX")
        self.assertIn("## Новости", markdown)
        self.assertIn("## Курсы валют", markdown)
        self.assertIn("## Фондовые индексы", markdown)


class TestRecordTimestamps(unittest.TestCase):

    def test_news_has_four_utc_timestamps(self):
        xml = (
            "<rss><channel><item>"
            "<title>News</title><link>https://example.com/1</link>"
            "<pubDate>Mon, 01 Jan 2024 00:00:00 GMT</pubDate>"
            "</item></channel></rss>"
        )
        item = ExternalCollector.parse_rss(
            xml, "test", 10, fetched_at_ms=1_000_000
        )[0]

        self.assertEqual(item.published_at_ms, 1704067200000)
        self.assertEqual(item.occurred_at_ms, 1704067200000)
        self.assertEqual(item.received_at_ms, 1_000_000)
        self.assertEqual(item.available_at_ms, 1_000_000)
        item.validate()

    def test_currency_received_time_used(self):
        items = ExternalCollector.parse_currencies(
            {
                "result": "success",
                "time_last_update_unix": 100,
                "rates": {"EUR": 1.1},
            },
            "USD",
            ["EUR"],
            received_at_ms=500,
        )

        self.assertEqual(items[0].occurred_at_ms, 100_000)
        self.assertEqual(items[0].published_at_ms, 100_000)
        self.assertEqual(items[0].received_at_ms, 500)
        self.assertEqual(items[0].available_at_ms, 100_000)

    def test_index_received_from_fetch(self):
        item = ExternalCollector.parse_cnbc(
            {"FormattedQuoteResult": {"FormattedQuote": [{
                "last": "100", "change_pct": "1%",
                "last_time": "2024-01-01", "name": "Index",
            }]}},
            "TEST",
            fetched_at_ms=900,
        )

        self.assertEqual(item.occurred_at_ms, 1704067200000)
        self.assertEqual(item.published_at_ms, 1704067200000)
        self.assertEqual(item.received_at_ms, 900)
        self.assertEqual(item.available_at_ms, 1704067200000)


if __name__ == "__main__":
    unittest.main()
