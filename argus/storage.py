"""Локальное хранилище с заменяемым интерфейсом."""

import sqlite3

from decimal import Decimal
from pathlib import Path
from typing import Protocol

from .domain import (
    Candle,
    CurrencyRate,
    FundingRate,
    MarketIndex,
    NewsItem,
    OpenInterest,
)
from .migrations import apply_migrations


class MarketRepository(Protocol):
    def save(self, candles: list[Candle]) -> None:
        ...

    def load(
        self,
        symbol: str,
        interval: int,
        limit: int,
        category: str = "spot",
    ) -> list[Candle]:
        ...


class SQLiteRepository:

    def __init__(
        self,
        path: str,
        migrations_dir: str | Path | None = None,
    ):
        file = Path(path)
        file.parent.mkdir(parents=True, exist_ok=True)

        self.connection = sqlite3.connect(file)

        self.connection.execute("PRAGMA journal_mode=WAL")
        self.connection.execute("PRAGMA synchronous=FULL")

        legacy_candles = self._detach_legacy_candles()
        apply_migrations(self.connection, migrations_dir)

        if legacy_candles:
            self._attach_legacy_candles()

    def _detach_legacy_candles(self) -> bool:
        pending = self.connection.execute(
            "SELECT 1 FROM sqlite_master "
            "WHERE type = 'table' AND name = 'candles_v1'"
        ).fetchone()

        if pending:
            return True

        columns = {
            row[1]
            for row in self.connection.execute(
                "PRAGMA table_info(candles)"
            )
        }

        if not columns or "category" in columns:
            return False

        self.connection.execute(
            "ALTER TABLE candles RENAME TO candles_v1"
        )
        self.connection.commit()
        return True

    def _attach_legacy_candles(self) -> None:
        with self.connection:
            self.connection.execute("""
                INSERT INTO candles (
                    category, symbol, interval, timestamp_ms,
                    open, high, low, close, volume, turnover,
                    occurred_at_ms, published_at_ms,
                    received_at_ms, available_at_ms
                )
                SELECT
                    'spot', symbol, interval, timestamp_ms,
                    open, high, low, close, volume, turnover,
                    timestamp_ms,
                    timestamp_ms + interval * 60000,
                    timestamp_ms + interval * 60000,
                    timestamp_ms + interval * 60000
                FROM candles_v1
            """)
            self.connection.execute("DROP TABLE candles_v1")

    def save(self, candles: list[Candle]) -> None:

        for candle in candles:
            candle.validate()

        rows = [
            (
                c.category,
                c.symbol,
                c.interval,
                c.timestamp_ms,
                str(c.open),
                str(c.high),
                str(c.low),
                str(c.close),
                str(c.volume),
                str(c.turnover),
                c.occurred_at_ms,
                c.published_at_ms,
                c.received_at_ms,
                c.available_at_ms,
            )
            for c in candles
        ]

        with self.connection:
            self.connection.executemany("""
                INSERT INTO candles (
                    category,
                    symbol,
                    interval,
                    timestamp_ms,
                    open,
                    high,
                    low,
                    close,
                    volume,
                    turnover,
                    occurred_at_ms,
                    published_at_ms,
                    received_at_ms,
                    available_at_ms
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (
                    category,
                    symbol,
                    interval,
                    timestamp_ms
                )
                DO NOTHING
            """, rows)

    def load(
        self,
        symbol: str,
        interval: int,
        limit: int,
        category: str = "spot",
    ) -> list[Candle]:

        rows = self.connection.execute("""
            SELECT
                symbol,
                interval,
                timestamp_ms,
                open,
                high,
                low,
                close,
                volume,
                turnover,
                category,
                occurred_at_ms,
                published_at_ms,
                received_at_ms,
                available_at_ms
            FROM candles
            WHERE category = ? AND symbol = ? AND interval = ?
            ORDER BY timestamp_ms DESC
            LIMIT ?
        """, (category, symbol, interval, limit)).fetchall()

        return [
            Candle(
                symbol=row[0],
                interval=row[1],
                timestamp_ms=row[2],
                open=Decimal(row[3]),
                high=Decimal(row[4]),
                low=Decimal(row[5]),
                close=Decimal(row[6]),
                volume=Decimal(row[7]),
                turnover=Decimal(row[8]),
                category=row[9],
                occurred_at_ms=row[10],
                published_at_ms=row[11],
                received_at_ms=row[12],
                available_at_ms=row[13],
            )
            for row in reversed(rows)
        ]

    def save_funding(self, items: list[FundingRate]) -> None:

        for item in items:
            item.validate()

        with self.connection:
            self.connection.executemany("""
                INSERT INTO funding_rates (
                    symbol, timestamp_ms, rate,
                    occurred_at_ms, published_at_ms,
                    received_at_ms, available_at_ms
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (symbol, timestamp_ms) DO NOTHING
            """, [
                (
                    i.symbol,
                    i.timestamp_ms,
                    str(i.rate),
                    i.occurred_at_ms,
                    i.published_at_ms,
                    i.received_at_ms,
                    i.available_at_ms,
                )
                for i in items
            ])

    def load_funding(self, symbol: str, limit: int) -> list[FundingRate]:

        rows = self.connection.execute("""
            SELECT
                symbol, timestamp_ms, rate,
                occurred_at_ms, published_at_ms,
                received_at_ms, available_at_ms
            FROM funding_rates
            WHERE symbol = ?
            ORDER BY timestamp_ms DESC
            LIMIT ?
        """, (symbol, limit)).fetchall()

        return [
            FundingRate(
                row[0],
                row[1],
                Decimal(row[2]),
                row[3],
                row[4],
                row[5],
                row[6],
            )
            for row in reversed(rows)
        ]

    def save_open_interest(self, items: list[OpenInterest]) -> None:

        for item in items:
            item.validate()

        with self.connection:
            self.connection.executemany("""
                INSERT INTO open_interest (
                    symbol, interval, timestamp_ms, value,
                    occurred_at_ms, published_at_ms,
                    received_at_ms, available_at_ms
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (symbol, interval, timestamp_ms) DO NOTHING
            """, [
                (
                    i.symbol,
                    i.interval,
                    i.timestamp_ms,
                    str(i.value),
                    i.occurred_at_ms,
                    i.published_at_ms,
                    i.received_at_ms,
                    i.available_at_ms,
                )
                for i in items
            ])

    def load_open_interest(
        self,
        symbol: str,
        interval: str,
        limit: int,
    ) -> list[OpenInterest]:

        rows = self.connection.execute("""
            SELECT
                symbol, interval, timestamp_ms, value,
                occurred_at_ms, published_at_ms,
                received_at_ms, available_at_ms
            FROM open_interest
            WHERE symbol = ? AND interval = ?
            ORDER BY timestamp_ms DESC
            LIMIT ?
        """, (symbol, interval, limit)).fetchall()

        return [
            OpenInterest(
                row[0],
                row[1],
                row[2],
                Decimal(row[3]),
                row[4],
                row[5],
                row[6],
                row[7],
            )
            for row in reversed(rows)
        ]

    def save_news(self, items: list[NewsItem]) -> None:

        for item in items:
            item.validate()

        with self.connection:
            self.connection.executemany("""
                INSERT INTO news (
                    source, title, link, summary,
                    published_at_ms, fetched_at_ms,
                    occurred_at_ms, received_at_ms, available_at_ms
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (source, link, title) DO NOTHING
            """, [
                (
                    i.source,
                    i.title,
                    i.link,
                    i.summary,
                    i.published_at_ms,
                    i.fetched_at_ms,
                    i.occurred_at_ms,
                    i.received_at_ms,
                    i.available_at_ms,
                )
                for i in items
            ])

    def load_news(self, limit: int) -> list[NewsItem]:

        rows = self.connection.execute("""
            SELECT
                source, title, link, summary,
                published_at_ms, fetched_at_ms,
                occurred_at_ms, received_at_ms, available_at_ms
            FROM news
            ORDER BY published_at_ms DESC, id DESC
            LIMIT ?
        """, (limit,)).fetchall()

        return [
            NewsItem(
                source=row[0],
                title=row[1],
                link=row[2],
                summary=row[3],
                published_at_ms=row[4],
                fetched_at_ms=row[5],
                occurred_at_ms=row[6],
                received_at_ms=row[7],
                available_at_ms=row[8],
            )
            for row in rows
        ]

    def count_news(self) -> int:
        return self.connection.execute(
            "SELECT COUNT(*) FROM news"
        ).fetchone()[0]

    def save_currency_rates(self, items: list[CurrencyRate]) -> None:

        for item in items:
            item.validate()

        with self.connection:
            self.connection.executemany("""
                INSERT INTO currency_rates (
                    source, base, quote, timestamp_ms, rate,
                    occurred_at_ms, published_at_ms,
                    received_at_ms, available_at_ms
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (source, base, quote, timestamp_ms)
                DO NOTHING
            """, [
                (
                    i.source,
                    i.base,
                    i.quote,
                    i.timestamp_ms,
                    str(i.rate),
                    i.occurred_at_ms,
                    i.published_at_ms,
                    i.received_at_ms,
                    i.available_at_ms,
                )
                for i in items
            ])

    def load_currency_rates(self, base: str) -> list[CurrencyRate]:

        rows = self.connection.execute("""
            SELECT
                c.source, c.base, c.quote, c.timestamp_ms, c.rate,
                c.occurred_at_ms, c.published_at_ms,
                c.received_at_ms, c.available_at_ms
            FROM currency_rates c
            JOIN (
                SELECT source, base, quote, MAX(timestamp_ms) AS ts
                FROM currency_rates
                WHERE base = ?
                GROUP BY source, base, quote
            ) latest
            ON c.source = latest.source
            AND c.base = latest.base
            AND c.quote = latest.quote
            AND c.timestamp_ms = latest.ts
            ORDER BY c.quote, c.source
        """, (base,)).fetchall()

        return [
            CurrencyRate(
                row[1],
                row[2],
                Decimal(row[4]),
                row[0],
                row[3],
                row[5],
                row[6],
                row[7],
                row[8],
            )
            for row in rows
        ]

    def save_market_indices(self, items: list[MarketIndex]) -> None:

        for item in items:
            item.validate()

        with self.connection:
            self.connection.executemany("""
                INSERT INTO market_indices (
                    source, symbol, timestamp_ms, name,
                    price, change_percent, as_of,
                    occurred_at_ms, published_at_ms,
                    received_at_ms, available_at_ms
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (source, symbol, timestamp_ms) DO NOTHING
            """, [
                (
                    i.source,
                    i.symbol,
                    i.timestamp_ms,
                    i.name,
                    str(i.price),
                    i.change_percent,
                    i.as_of,
                    i.occurred_at_ms,
                    i.published_at_ms,
                    i.received_at_ms,
                    i.available_at_ms,
                )
                for i in items
            ])

    def load_market_indices(self) -> list[MarketIndex]:

        rows = self.connection.execute("""
            SELECT
                m.source, m.symbol, m.timestamp_ms, m.name,
                m.price, m.change_percent, m.as_of,
                m.occurred_at_ms, m.published_at_ms,
                m.received_at_ms, m.available_at_ms
            FROM market_indices m
            JOIN (
                SELECT source, symbol, MAX(timestamp_ms) AS ts
                FROM market_indices
                GROUP BY source, symbol
            ) latest
            ON m.source = latest.source
            AND m.symbol = latest.symbol
            AND m.timestamp_ms = latest.ts
            ORDER BY m.symbol, m.source
        """).fetchall()

        return [
            MarketIndex(
                row[1],
                row[3],
                Decimal(row[4]),
                row[5],
                row[0],
                row[6],
                row[2],
                row[7],
                row[8],
                row[9],
                row[10],
            )
            for row in rows
        ]

    def close(self) -> None:
        self.connection.close()
