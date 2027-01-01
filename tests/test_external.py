"""Тесты внешних данных, хранилища и отчётов."""

import json
import tempfile
import unittest

from decimal import Decimal
from pathlib import Path

from argus.domain import (
    CurrencyRate,
    MacroObservation,
    MarketIndex,
    NewsItem,
)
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

ATOM_SAMPLE = """<?xml version="1.0" encoding="utf-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <title>Regulator</title>
  <entry>
    <title>Statement on digital assets</title>
    <link rel="self" href="https://example.com/self"/>
    <link rel="alternate" href="https://example.com/atom/1"/>
    <summary>Plain &amp; simple summary</summary>
    <published>2026-12-30T12:00:00Z</published>
  </entry>
  <entry>
    <title>Enforcement action</title>
    <link href="https://example.com/atom/2"/>
    <content type="html">&lt;p&gt;Details here&lt;/p&gt;</content>
    <updated>2026-12-30T13:00:00Z</updated>
  </entry>
</feed>
"""

BYBIT_ANNOUNCEMENTS_SAMPLE = {
    "retCode": 0,
    "retMsg": "OK",
    "result": {
        "list": [{
            "title": "Maintenance notice",
            "description": "",
            "url": "https://announcements.bybit.com/en-US/article/1",
            "dateTimestamp": 1797602400000,
            "publishTime": 1797838815000,
        }, {
            "title": "New listing",
            "description": "<b>New</b> pair",
            "url": "https://announcements.bybit.com/en-US/article/2",
            "publishTime": 1797838815,
        }],
        "total": 2,
    },
}

FRED_SAMPLE = {
    "realtime_start": "2020-01-01",
    "realtime_end": "2021-12-31",
    "observations": [
        {
            "realtime_start": "2020-03-06",
            "realtime_end": "2020-04-02",
            "date": "2020-01-01",
            "value": "152186",
        },
        {
            "realtime_start": "2020-04-03",
            "realtime_end": "2021-02-04",
            "date": "2020-01-01",
            "value": "152212",
        },
        {
            "realtime_start": "2020-04-03",
            "realtime_end": "2020-05-07",
            "date": "2020-02-01",
            "value": ".",
        },
    ],
}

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

    def test_atom(self):
        items = ExternalCollector.parse_rss(
            ATOM_SAMPLE, "regulator", limit=10, fetched_at_ms=1000
        )

        self.assertEqual(len(items), 2)
        self.assertEqual(items[0].title, "Statement on digital assets")
        self.assertEqual(items[0].link, "https://example.com/atom/1")
        self.assertEqual(items[0].summary, "Plain & simple summary")
        self.assertEqual(
            items[0].published_at_ms, 1798632000000
        )
        self.assertEqual(items[1].link, "https://example.com/atom/2")
        self.assertEqual(items[1].summary, "Details here")
        self.assertEqual(
            items[1].published_at_ms, 1798635600000
        )

    def test_atom_limit(self):
        items = ExternalCollector.parse_rss(
            ATOM_SAMPLE, "regulator", limit=1, fetched_at_ms=1000
        )

        self.assertEqual(len(items), 1)

    def test_bybit_announcements(self):
        items = ExternalCollector.parse_bybit_announcements(
            BYBIT_ANNOUNCEMENTS_SAMPLE,
            "bybit-announcements",
            limit=10,
            fetched_at_ms=1000,
        )

        self.assertEqual(len(items), 2)
        self.assertEqual(items[0].title, "Maintenance notice")
        self.assertEqual(items[0].summary, "Maintenance notice")
        self.assertEqual(items[0].published_at_ms, 1797838815000)
        self.assertEqual(items[1].summary, "New pair")
        self.assertEqual(items[1].published_at_ms, 1797838815000)
        self.assertEqual(items[1].source, "bybit-announcements")

    def test_bybit_announcements_error(self):
        with self.assertRaises(RuntimeError):
            ExternalCollector.parse_bybit_announcements(
                {"retCode": 10001, "retMsg": "error"},
                "bybit-announcements",
                10,
                1000,
            )

        with self.assertRaises(RuntimeError):
            ExternalCollector.parse_bybit_announcements(
                {"retCode": 0, "result": {}},
                "bybit-announcements",
                10,
                1000,
            )

    def test_config_rejects_bad_bybit_announcements(self):
        from argus.config import validate_config

        config = {
            "trading_mode": "paper",
            "live_execution": False,
            "max_leverage": 1,
            "markets": {"spot": ["BTCUSDT"]},
            "candle_limit": 200,
            "news": {
                "feeds": [],
                "bybit_announcements": {
                    "enabled": True,
                    "locale": "en-US",
                    "limit": 0,
                },
            },
        }

        with self.assertRaises(ValueError):
            validate_config(config)

    def test_fred_vintages(self):
        items = ExternalCollector.parse_fred_vintages(
            FRED_SAMPLE,
            "PAYEMS",
            5000,
            category="employment",
        )

        self.assertEqual(len(items), 2)
        self.assertEqual(items[0].value, Decimal("152186"))
        self.assertEqual(items[1].value, Decimal("152212"))
        self.assertEqual(items[0].realtime_start, "2020-03-06")
        self.assertEqual(items[1].realtime_start, "2020-04-03")
        self.assertEqual(items[0].category, "employment")
        self.assertEqual(items[0].received_at_ms, 5000)
        self.assertEqual(items[0].occurred_at_ms, 1577836800000)
        self.assertEqual(items[0].available_at_ms, 1583452800000)
        self.assertEqual(items[0].published_at_ms, 1583452800000)

    def test_fred_fetch_splits_vintage_windows(self):
        from unittest.mock import patch
        from urllib.parse import parse_qs, urlsplit

        observations_calls = []

        def fake_fetch_json(url):
            query = parse_qs(urlsplit(url).query)

            if "vintagedates" in url:
                return {
                    "count": 3,
                    "vintage_dates": [
                        "2020-01-01", "2020-01-02", "2020-01-03"
                    ],
                }

            observations_calls.append(query)
            return {
                "observations": [{
                    "date": "2020-01-01",
                    "realtime_start": query["realtime_start"][0],
                    "realtime_end": query["realtime_end"][0],
                    "value": "1.5",
                }]
            }

        with patch("argus.external.fetch_json", fake_fetch_json):
            items = ExternalCollector().fetch_fred_vintages(
                ["DFF"],
                observation_start="2020-01-01",
                realtime_end="9999-12-31",
                api_key="test-key",
                now_ms=1000,
                chunk_size=2,
            )

        self.assertEqual(len(observations_calls), 2)
        self.assertEqual(
            observations_calls[0]["realtime_start"], ["2020-01-01"]
        )
        self.assertEqual(
            observations_calls[0]["realtime_end"], ["2020-01-02"]
        )
        self.assertEqual(
            observations_calls[1]["realtime_start"], ["2020-01-03"]
        )
        self.assertEqual(
            observations_calls[1]["realtime_end"], ["9999-12-31"]
        )
        self.assertEqual(len(items), 2)
        self.assertEqual(items[0].category, "macro")

    def test_fred_invalid(self):
        with self.assertRaises(RuntimeError):
            ExternalCollector.parse_fred_vintages(
                {"observations": "bad"}, "DFF", 1000
            )

        with self.assertRaises(RuntimeError):
            ExternalCollector().fetch_fred_vintages(
                ["DFF"], api_key=""
            )

    def test_macro_observation_validation(self):
        item = MacroObservation(
            "DFF", "rate", "2020-01-01", "2020-01-02",
            "2020-01-03", Decimal("1.5"),
        )
        item.validate()

        with self.assertRaises(ValueError):
            MacroObservation(
                "DFF", "rate", "2020-01-01", "2020-01-03",
                "2020-01-02", Decimal("1.5"),
            ).validate()

    def test_config_rejects_bad_macro(self):
        from argus.config import validate_config

        config = {
            "trading_mode": "paper",
            "live_execution": False,
            "max_leverage": 1,
            "markets": {"spot": ["BTCUSDT"]},
            "candle_limit": 200,
            "macro": {
                "enabled": True,
                "provider": "fred",
                "series": [
                    {"id": "DFF", "category": "rate"},
                    {"id": "DFF", "category": "rate"},
                ],
            },
        }

        with self.assertRaises(ValueError):
            validate_config(config)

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

    def test_macro_vintages_preserved(self):
        first = MacroObservation(
            "PAYEMS", "employment", "2020-01-01",
            "2020-03-06", "2020-04-02", Decimal("152186"),
            received_at_ms=5000,
        )
        revised = MacroObservation(
            "PAYEMS", "employment", "2020-01-01",
            "2020-04-03", "2021-02-04", Decimal("152212"),
            received_at_ms=5000,
        )

        self.storage.save_macro_observations([first, revised])
        self.storage.save_macro_observations([first])
        loaded = self.storage.load_macro_observations("PAYEMS", 10)

        self.assertEqual(len(loaded), 2)
        self.assertEqual(loaded[0].value, Decimal("152186"))
        self.assertEqual(loaded[1].value, Decimal("152212"))
        self.assertEqual(loaded[0].received_at_ms, 5000)
        self.assertEqual(loaded[1].realtime_start, "2020-04-03")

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
