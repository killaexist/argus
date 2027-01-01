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


CANDLES_SCHEMA = """
    CREATE TABLE IF NOT EXISTS candles (
        category TEXT NOT NULL DEFAULT 'spot',
        symbol TEXT NOT NULL,
        interval INTEGER NOT NULL,
        timestamp_ms INTEGER NOT NULL,
        open TEXT NOT NULL,
        high TEXT NOT NULL,
        low TEXT NOT NULL,
        close TEXT NOT NULL,
        volume TEXT NOT NULL,
        turnover TEXT NOT NULL,

        PRIMARY KEY (
            category,
            symbol,
            interval,
            timestamp_ms
        )
    )
"""

FUNDING_SCHEMA = """
    CREATE TABLE IF NOT EXISTS funding_rates (
        symbol TEXT NOT NULL,
        timestamp_ms INTEGER NOT NULL,
        rate TEXT NOT NULL,

        PRIMARY KEY (symbol, timestamp_ms)
    )
"""

NEWS_SCHEMA = """
    CREATE TABLE IF NOT EXISTS news (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        source TEXT NOT NULL,
        title TEXT NOT NULL,
        link TEXT NOT NULL,
        summary TEXT NOT NULL,
        published_at_ms INTEGER NOT NULL,
        fetched_at_ms INTEGER NOT NULL,

        UNIQUE (source, link, title)
    )
"""

CURRENCY_SCHEMA = """
    CREATE TABLE IF NOT EXISTS currency_rates (
        source TEXT NOT NULL,
        base TEXT NOT NULL,
        quote TEXT NOT NULL,
        timestamp_ms INTEGER NOT NULL,
        rate TEXT NOT NULL,

        PRIMARY KEY (source, base, quote, timestamp_ms)
    )
"""

INDICES_SCHEMA = """
    CREATE TABLE IF NOT EXISTS market_indices (
        source TEXT NOT NULL,
        symbol TEXT NOT NULL,
        timestamp_ms INTEGER NOT NULL,
        name TEXT NOT NULL,
        price TEXT NOT NULL,
        change_percent REAL NOT NULL,
        as_of TEXT NOT NULL,

        PRIMARY KEY (source, symbol, timestamp_ms)
    )
"""

PAPER_ACCOUNT_SCHEMA = """
    CREATE TABLE IF NOT EXISTS paper_account (
        id INTEGER PRIMARY KEY CHECK (id = 1),
        initial_equity TEXT NOT NULL,
        created_at_ms INTEGER NOT NULL
    )
"""

PAPER_POSITIONS_SCHEMA = """
    CREATE TABLE IF NOT EXISTS paper_positions (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        created_at_ms INTEGER NOT NULL,
        opened_at_ms INTEGER,
        closed_at_ms INTEGER,
        symbol TEXT NOT NULL,
        category TEXT NOT NULL,
        side TEXT NOT NULL,
        confidence TEXT NOT NULL,
        entry TEXT NOT NULL,
        stop TEXT NOT NULL,
        target TEXT NOT NULL,
        quantity TEXT NOT NULL,
        horizon_days INTEGER NOT NULL,
        funding_rate TEXT NOT NULL DEFAULT '0',
        fee_rate TEXT NOT NULL,
        slippage TEXT NOT NULL,
        status TEXT NOT NULL,
        exit_price TEXT,
        close_reason TEXT NOT NULL DEFAULT '',
        gross_pnl TEXT NOT NULL DEFAULT '0',
        fees TEXT NOT NULL DEFAULT '0',
        funding TEXT NOT NULL DEFAULT '0',
        net_pnl TEXT NOT NULL DEFAULT '0'
    )
"""

OPEN_INTEREST_SCHEMA = """
    CREATE TABLE IF NOT EXISTS open_interest (
        symbol TEXT NOT NULL,
        interval TEXT NOT NULL,
        timestamp_ms INTEGER NOT NULL,
        value TEXT NOT NULL,

        PRIMARY KEY (symbol, interval, timestamp_ms)
    )
"""


class SQLiteRepository:

    def __init__(self, path: str):
        file = Path(path)
        file.parent.mkdir(parents=True, exist_ok=True)

        self.connection = sqlite3.connect(file)

        self.connection.execute("PRAGMA journal_mode=WAL")
        self.connection.execute("PRAGMA synchronous=FULL")

        with self.connection:
            self._migrate_candles()
            self.connection.execute(CANDLES_SCHEMA)
            self.connection.execute(FUNDING_SCHEMA)
            self.connection.execute(OPEN_INTEREST_SCHEMA)
            self.connection.execute(NEWS_SCHEMA)
            self.connection.execute(CURRENCY_SCHEMA)
            self.connection.execute(INDICES_SCHEMA)
            self.connection.execute(PAPER_ACCOUNT_SCHEMA)
            self.connection.execute(PAPER_POSITIONS_SCHEMA)

    def _migrate_candles(self) -> None:
        columns = {
            row[1]
            for row in self.connection.execute(
                "PRAGMA table_info(candles)"
            )
        }

        if not columns or "category" in columns:
            return

        self.connection.execute(
            "ALTER TABLE candles RENAME TO candles_v1"
        )
        self.connection.execute(CANDLES_SCHEMA)
        self.connection.execute("""
            INSERT INTO candles (
                category, symbol, interval, timestamp_ms,
                open, high, low, close, volume, turnover
            )
            SELECT
                'spot', symbol, interval, timestamp_ms,
                open, high, low, close, volume, turnover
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
                    turnover
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
                category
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
            )
            for row in reversed(rows)
        ]

    def save_funding(self, items: list[FundingRate]) -> None:

        for item in items:
            item.validate()

        with self.connection:
            self.connection.executemany("""
                INSERT INTO funding_rates (symbol, timestamp_ms, rate)
                VALUES (?, ?, ?)
                ON CONFLICT (symbol, timestamp_ms) DO NOTHING
            """, [
                (i.symbol, i.timestamp_ms, str(i.rate))
                for i in items
            ])

    def load_funding(self, symbol: str, limit: int) -> list[FundingRate]:

        rows = self.connection.execute("""
            SELECT symbol, timestamp_ms, rate
            FROM funding_rates
            WHERE symbol = ?
            ORDER BY timestamp_ms DESC
            LIMIT ?
        """, (symbol, limit)).fetchall()

        return [
            FundingRate(row[0], row[1], Decimal(row[2]))
            for row in reversed(rows)
        ]

    def save_open_interest(self, items: list[OpenInterest]) -> None:

        for item in items:
            item.validate()

        with self.connection:
            self.connection.executemany("""
                INSERT INTO open_interest (
                    symbol, interval, timestamp_ms, value
                )
                VALUES (?, ?, ?, ?)
                ON CONFLICT (symbol, interval, timestamp_ms) DO NOTHING
            """, [
                (i.symbol, i.interval, i.timestamp_ms, str(i.value))
                for i in items
            ])

    def load_open_interest(
        self,
        symbol: str,
        interval: str,
        limit: int,
    ) -> list[OpenInterest]:

        rows = self.connection.execute("""
            SELECT symbol, interval, timestamp_ms, value
            FROM open_interest
            WHERE symbol = ? AND interval = ?
            ORDER BY timestamp_ms DESC
            LIMIT ?
        """, (symbol, interval, limit)).fetchall()

        return [
            OpenInterest(row[0], row[1], row[2], Decimal(row[3]))
            for row in reversed(rows)
        ]

    def save_news(self, items: list[NewsItem]) -> None:

        for item in items:
            item.validate()

        with self.connection:
            self.connection.executemany("""
                INSERT INTO news (
                    source, title, link, summary,
                    published_at_ms, fetched_at_ms
                )
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT (source, link, title) DO NOTHING
            """, [
                (
                    i.source,
                    i.title,
                    i.link,
                    i.summary,
                    i.published_at_ms,
                    i.fetched_at_ms,
                )
                for i in items
            ])

    def load_news(self, limit: int) -> list[NewsItem]:

        rows = self.connection.execute("""
            SELECT
                source, title, link, summary,
                published_at_ms, fetched_at_ms
            FROM news
            ORDER BY published_at_ms DESC, id DESC
            LIMIT ?
        """, (limit,)).fetchall()

        return [NewsItem(*row) for row in rows]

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
                    source, base, quote, timestamp_ms, rate
                )
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT (source, base, quote, timestamp_ms)
                DO NOTHING
            """, [
                (
                    i.source,
                    i.base,
                    i.quote,
                    i.timestamp_ms,
                    str(i.rate),
                )
                for i in items
            ])

    def load_currency_rates(self, base: str) -> list[CurrencyRate]:

        rows = self.connection.execute("""
            SELECT
                c.source, c.base, c.quote, c.timestamp_ms, c.rate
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
            CurrencyRate(row[1], row[2], Decimal(row[4]), row[0], row[3])
            for row in rows
        ]

    def save_market_indices(self, items: list[MarketIndex]) -> None:

        for item in items:
            item.validate()

        with self.connection:
            self.connection.executemany("""
                INSERT INTO market_indices (
                    source, symbol, timestamp_ms, name,
                    price, change_percent, as_of
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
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
                )
                for i in items
            ])

    def load_market_indices(self) -> list[MarketIndex]:

        rows = self.connection.execute("""
            SELECT
                m.source, m.symbol, m.timestamp_ms, m.name,
                m.price, m.change_percent, m.as_of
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
            )
            for row in rows
        ]

    def close(self) -> None:
        self.connection.close()
