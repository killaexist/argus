"""Локальное хранилище с заменяемым интерфейсом."""

import json
import sqlite3

from decimal import Decimal
from pathlib import Path
from typing import Protocol

from .domain import (
    Candle,
    CurrencyRate,
    FundingRate,
    MacroObservation,
    MarketIndex,
    NewsItem,
    OpenInterest,
    OrderBookUpdate,
    Ticker,
    Trade,
)
from .migrations import apply_migrations
from .quality import cluster_key_for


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

        self.rebuild_news_clusters()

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
                    occurred_at_ms, received_at_ms, available_at_ms,
                    source_type, source_reliability, verified
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (source, link, title) DO UPDATE SET
                    source_type = excluded.source_type,
                    source_reliability = excluded.source_reliability,
                    verified = excluded.verified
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
                    i.source_type,
                    i.source_reliability,
                    int(i.verified),
                )
                for i in items
            ])

        self.rebuild_news_clusters()

    def load_news(self, limit: int) -> list[NewsItem]:

        rows = self.connection.execute("""
            SELECT
                source, title, link, summary,
                published_at_ms, fetched_at_ms,
                occurred_at_ms, received_at_ms, available_at_ms,
                source_type, source_reliability, verified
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
                source_type=row[9],
                source_reliability=row[10],
                verified=bool(row[11]),
            )
            for row in rows
        ]

    def rebuild_news_clusters(self) -> None:
        columns = {
            row[1]
            for row in self.connection.execute(
                "PRAGMA table_info(news)"
            )
        }
        cluster_table = self.connection.execute(
            "SELECT 1 FROM sqlite_master "
            "WHERE type = 'table' AND name = 'news_clusters'"
        ).fetchone()

        if (
            not cluster_table
            or not {
                "occurred_at_ms", "received_at_ms", "available_at_ms",
                "source_type", "source_reliability", "verified",
                "cluster_key",
            }.issubset(columns)
        ):
            return

        rows = self.connection.execute("""
            SELECT
                id, source, title, link, summary,
                published_at_ms, fetched_at_ms,
                occurred_at_ms, received_at_ms, available_at_ms,
                source_type, source_reliability, verified
            FROM news
            ORDER BY published_at_ms, id
        """).fetchall()
        groups: dict[str, list[tuple[int, NewsItem]]] = {}

        for row in rows:
            item = NewsItem(
                source=row[1],
                title=row[2],
                link=row[3],
                summary=row[4],
                published_at_ms=row[5],
                fetched_at_ms=row[6],
                occurred_at_ms=row[7],
                received_at_ms=row[8],
                available_at_ms=row[9],
                source_type=row[10],
                source_reliability=row[11],
                verified=bool(row[12]),
            )
            key = cluster_key_for(item.title, item.link)
            groups.setdefault(key, []).append((row[0], item))

        with self.connection:
            self.connection.execute("DELETE FROM news_clusters")

            for key, members in groups.items():
                items = [item for _, item in members]
                first = min(
                    items,
                    key=lambda item: (
                        item.published_at_ms, item.source
                    ),
                )
                sources = sorted({item.source for item in items})
                verified = any(item.verified for item in items)
                self.connection.executemany(
                    "UPDATE news SET cluster_key = ? WHERE id = ?",
                    [(key, row_id) for row_id, _ in members],
                )
                self.connection.execute("""
                    INSERT INTO news_clusters (
                        cluster_key, title, article_count, source_count,
                        sources, confirmation_count, verified,
                        first_published_at_ms, last_published_at_ms
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (
                    key,
                    first.title,
                    len(items),
                    len(sources),
                    json.dumps(sources, ensure_ascii=False),
                    1,
                    int(verified),
                    min(item.published_at_ms for item in items),
                    max(item.published_at_ms for item in items),
                ))

    def load_news_clusters(self, limit: int = 100) -> list[dict]:
        rows = self.connection.execute("""
            SELECT
                cluster_key, title, article_count, source_count,
                sources, confirmation_count, verified,
                first_published_at_ms, last_published_at_ms
            FROM news_clusters
            ORDER BY last_published_at_ms DESC
            LIMIT ?
        """, (limit,)).fetchall()

        return [
            {
                "cluster_key": row[0],
                "title": row[1],
                "article_count": row[2],
                "source_count": row[3],
                "sources": json.loads(row[4]),
                "confirmation_count": row[5],
                "verified": bool(row[6]),
                "first_published_at_ms": row[7],
                "last_published_at_ms": row[8],
            }
            for row in rows
        ]

    def count_news_clusters(self) -> int:
        return self.connection.execute(
            "SELECT COUNT(*) FROM news_clusters"
        ).fetchone()[0]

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


    @staticmethod
    def _optional_text(value: Decimal | None) -> str | None:
        return None if value is None else str(value)

    @staticmethod
    def _levels_text(levels) -> str:
        return json.dumps([
            [str(price), str(size)] for price, size in levels
        ])

    @staticmethod
    def _levels_value(raw: str) -> tuple:
        return tuple(
            (Decimal(price), Decimal(size))
            for price, size in json.loads(raw)
        )

    def save_trades(self, items: list[Trade]) -> None:

        for item in items:
            item.validate()

        with self.connection:
            self.connection.executemany("""
                INSERT INTO trades (
                    symbol, trade_id, side, price, quantity,
                    timestamp_ms, occurred_at_ms, published_at_ms,
                    received_at_ms, available_at_ms
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (symbol, trade_id) DO NOTHING
            """, [
                (
                    i.symbol,
                    i.trade_id,
                    i.side,
                    str(i.price),
                    str(i.quantity),
                    i.timestamp_ms,
                    i.occurred_at_ms,
                    i.published_at_ms,
                    i.received_at_ms,
                    i.available_at_ms,
                )
                for i in items
            ])

    def load_trades(
        self,
        symbol: str,
        limit: int,
        since_ms: int | None = None,
    ) -> list[Trade]:

        query = """
            SELECT
                symbol, trade_id, side, price, quantity,
                timestamp_ms, occurred_at_ms, published_at_ms,
                received_at_ms, available_at_ms
            FROM trades
            WHERE symbol = ?
        """
        params: list = [symbol]

        if since_ms is not None:
            query += " AND timestamp_ms > ?"
            params.append(since_ms)

        query += " ORDER BY timestamp_ms DESC, trade_id DESC LIMIT ?"
        params.append(limit)
        rows = self.connection.execute(query, params).fetchall()

        return [
            Trade(
                symbol=row[0],
                trade_id=row[1],
                side=row[2],
                price=Decimal(row[3]),
                quantity=Decimal(row[4]),
                timestamp_ms=row[5],
                occurred_at_ms=row[6],
                published_at_ms=row[7],
                received_at_ms=row[8],
                available_at_ms=row[9],
            )
            for row in reversed(rows)
        ]

    def latest_trade_timestamp(self, symbol: str) -> int | None:
        row = self.connection.execute(
            "SELECT MAX(timestamp_ms) FROM trades WHERE symbol = ?",
            (symbol,),
        ).fetchone()
        return None if row is None or row[0] is None else int(row[0])

    def save_orderbook(self, item: OrderBookUpdate) -> None:
        item.validate()

        with self.connection:
            self.connection.execute("""
                INSERT INTO orderbook_events (
                    symbol, timestamp_ms, update_id, kind,
                    bids, asks, occurred_at_ms, published_at_ms,
                    received_at_ms, available_at_ms
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (symbol, timestamp_ms, update_id, kind)
                DO NOTHING
            """, (
                item.symbol,
                item.timestamp_ms,
                item.update_id,
                item.kind,
                self._levels_text(item.bids),
                self._levels_text(item.asks),
                item.occurred_at_ms,
                item.published_at_ms,
                item.received_at_ms,
                item.available_at_ms,
            ))

    def load_orderbook_events(
        self,
        symbol: str,
        limit: int = 100,
    ) -> list[OrderBookUpdate]:

        rows = self.connection.execute("""
            SELECT
                symbol, timestamp_ms, update_id, kind,
                bids, asks, occurred_at_ms, published_at_ms,
                received_at_ms, available_at_ms
            FROM orderbook_events
            WHERE symbol = ?
            ORDER BY timestamp_ms DESC, update_id DESC
            LIMIT ?
        """, (symbol, limit)).fetchall()

        return [
            OrderBookUpdate(
                symbol=row[0],
                timestamp_ms=row[1],
                update_id=row[2],
                kind=row[3],
                bids=self._levels_value(row[4]),
                asks=self._levels_value(row[5]),
                occurred_at_ms=row[6],
                published_at_ms=row[7],
                received_at_ms=row[8],
                available_at_ms=row[9],
            )
            for row in reversed(rows)
        ]

    def save_tickers(self, items: list[Ticker]) -> None:

        for item in items:
            item.validate()

        with self.connection:
            self.connection.executemany("""
                INSERT INTO tickers (
                    symbol, timestamp_ms, last_price,
                    bid_price, bid_size, ask_price, ask_size,
                    volume_24h, turnover_24h, high_24h, low_24h,
                    change_24h_percent, occurred_at_ms, published_at_ms,
                    received_at_ms, available_at_ms
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (symbol, timestamp_ms) DO NOTHING
            """, [
                (
                    i.symbol,
                    i.timestamp_ms,
                    str(i.last_price),
                    self._optional_text(i.bid_price),
                    self._optional_text(i.bid_size),
                    self._optional_text(i.ask_price),
                    self._optional_text(i.ask_size),
                    str(i.volume_24h),
                    str(i.turnover_24h),
                    self._optional_text(i.high_24h),
                    self._optional_text(i.low_24h),
                    str(i.change_24h_percent),
                    i.occurred_at_ms,
                    i.published_at_ms,
                    i.received_at_ms,
                    i.available_at_ms,
                )
                for i in items
            ])

    def load_tickers(self, symbol: str, limit: int) -> list[Ticker]:

        rows = self.connection.execute("""
            SELECT
                symbol, timestamp_ms, last_price,
                bid_price, bid_size, ask_price, ask_size,
                volume_24h, turnover_24h, high_24h, low_24h,
                change_24h_percent, occurred_at_ms, published_at_ms,
                received_at_ms, available_at_ms
            FROM tickers
            WHERE symbol = ?
            ORDER BY timestamp_ms DESC
            LIMIT ?
        """, (symbol, limit)).fetchall()

        def optional(value):
            return None if value is None else Decimal(value)

        return [
            Ticker(
                symbol=row[0],
                timestamp_ms=row[1],
                last_price=Decimal(row[2]),
                bid_price=optional(row[3]),
                bid_size=optional(row[4]),
                ask_price=optional(row[5]),
                ask_size=optional(row[6]),
                volume_24h=Decimal(row[7]),
                turnover_24h=Decimal(row[8]),
                high_24h=optional(row[9]),
                low_24h=optional(row[10]),
                change_24h_percent=Decimal(row[11]),
                occurred_at_ms=row[12],
                published_at_ms=row[13],
                received_at_ms=row[14],
                available_at_ms=row[15],
            )
            for row in reversed(rows)
        ]

    def close(self) -> None:
        self.connection.close()


    def save_macro_observations(
        self, items: list[MacroObservation]
    ) -> None:

        for item in items:
            item.validate()

        with self.connection:
            self.connection.executemany("""
                INSERT INTO macro_vintages (
                    series_id, category, observation_date,
                    realtime_start, realtime_end, value, source,
                    occurred_at_ms, published_at_ms,
                    received_at_ms, available_at_ms
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (
                    series_id, observation_date,
                    realtime_start, realtime_end
                ) DO NOTHING
            """, [
                (
                    i.series_id,
                    i.category,
                    i.observation_date,
                    i.realtime_start,
                    i.realtime_end,
                    str(i.value),
                    i.source,
                    i.occurred_at_ms,
                    i.published_at_ms,
                    i.received_at_ms,
                    i.available_at_ms,
                )
                for i in items
            ])

    def load_macro_observations(
        self, series_id: str, limit: int = 100
    ) -> list[MacroObservation]:

        rows = self.connection.execute("""
            SELECT
                series_id, category, observation_date,
                realtime_start, realtime_end, value, source,
                occurred_at_ms, published_at_ms,
                received_at_ms, available_at_ms
            FROM macro_vintages
            WHERE series_id = ?
            ORDER BY observation_date DESC, realtime_start DESC
            LIMIT ?
        """, (series_id, limit)).fetchall()

        return [
            MacroObservation(
                series_id=row[0],
                category=row[1],
                observation_date=row[2],
                realtime_start=row[3],
                realtime_end=row[4],
                value=Decimal(row[5]),
                source=row[6],
                occurred_at_ms=row[7],
                published_at_ms=row[8],
                received_at_ms=row[9],
                available_at_ms=row[10],
            )
            for row in reversed(rows)
        ]

    def count_macro_observations(self) -> int:
        return self.connection.execute(
            "SELECT COUNT(*) FROM macro_vintages"
        ).fetchone()[0]


    def latest_news_timestamp(self) -> int | None:
        row = self.connection.execute(
            "SELECT MAX(published_at_ms) FROM news"
        ).fetchone()
        return None if row is None or row[0] is None else int(row[0])

    def latest_macro_timestamp(self, series_id: str) -> int | None:
        row = self.connection.execute(
            "SELECT MAX(available_at_ms) FROM macro_vintages "
            "WHERE series_id = ?",
            (series_id,),
        ).fetchone()
        return None if row is None or row[0] is None else int(row[0])


    def save_experiment(self, record: dict) -> None:
        with self.connection:
            self.connection.execute("""
                INSERT INTO experiments (
                    experiment_id, created_at_ms, strategy, status,
                    code_version, data_version, config_hash,
                    parameters, metrics, error
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (experiment_id) DO NOTHING
            """, (
                record["experiment_id"],
                int(record["created_at_ms"]),
                record["strategy"],
                record["status"],
                record["code_version"],
                record["data_version"],
                record["config_hash"],
                json.dumps(
                    record.get("parameters", {}),
                    ensure_ascii=False, sort_keys=True, default=str,
                ),
                json.dumps(
                    record.get("metrics", {}),
                    ensure_ascii=False, sort_keys=True, default=str,
                ),
                record.get("error", ""),
            ))

    def load_experiments(self, limit: int = 100) -> list[dict]:
        rows = self.connection.execute("""
            SELECT
                experiment_id, created_at_ms, strategy, status,
                code_version, data_version, config_hash,
                parameters, metrics, error
            FROM experiments
            ORDER BY created_at_ms DESC, experiment_id DESC
            LIMIT ?
        """, (limit,)).fetchall()

        return [
            {
                "experiment_id": row[0],
                "created_at_ms": row[1],
                "strategy": row[2],
                "status": row[3],
                "code_version": row[4],
                "data_version": row[5],
                "config_hash": row[6],
                "parameters": json.loads(row[7]),
                "metrics": json.loads(row[8]),
                "error": row[9],
            }
            for row in reversed(rows)
        ]

    def count_experiments(self) -> int:
        return self.connection.execute(
            "SELECT COUNT(*) FROM experiments"
        ).fetchone()[0]

    def save_challenger(self, proposal: dict) -> int:
        with self.connection:
            cursor = self.connection.execute("""
                INSERT INTO challenger_proposals (
                    name, experiment_id, metrics, status, created_at_ms,
                    decided_at_ms, decided_by, reason
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                proposal["name"],
                proposal["experiment_id"],
                json.dumps(
                    proposal.get("metrics", {}),
                    ensure_ascii=False, sort_keys=True, default=str,
                ),
                proposal.get("status", "pending"),
                int(proposal["created_at_ms"]),
                proposal.get("decided_at_ms"),
                proposal.get("decided_by"),
                proposal.get("reason", ""),
            ))
            return int(cursor.lastrowid or 0)

    def _challenger_row(self, row) -> dict:
        return {
            "id": row[0],
            "name": row[1],
            "experiment_id": row[2],
            "metrics": json.loads(row[3]),
            "status": row[4],
            "created_at_ms": row[5],
            "decided_at_ms": row[6],
            "decided_by": row[7],
            "reason": row[8],
        }

    def load_challenger(self, proposal_id: int) -> dict | None:
        row = self.connection.execute("""
            SELECT
                id, name, experiment_id, metrics, status,
                created_at_ms, decided_at_ms, decided_by, reason
            FROM challenger_proposals
            WHERE id = ?
        """, (proposal_id,)).fetchone()
        return None if row is None else self._challenger_row(row)

    def list_challengers(self, limit: int = 100) -> list[dict]:
        rows = self.connection.execute("""
            SELECT
                id, name, experiment_id, metrics, status,
                created_at_ms, decided_at_ms, decided_by, reason
            FROM challenger_proposals
            ORDER BY created_at_ms DESC, id DESC
            LIMIT ?
        """, (limit,)).fetchall()
        return [
            self._challenger_row(row) for row in reversed(rows)
        ]

    def update_challenger(
        self,
        proposal_id: int,
        status: str,
        decided_at_ms: int | None = None,
        decided_by: str | None = None,
        reason: str = "",
    ) -> None:
        with self.connection:
            self.connection.execute("""
                UPDATE challenger_proposals
                SET status = ?, decided_at_ms = ?,
                    decided_by = ?, reason = ?
                WHERE id = ?
            """, (
                status, decided_at_ms, decided_by, reason, proposal_id
            ))

    def save_champion(self, record: dict) -> None:
        with self.connection:
            self.connection.execute("""
                INSERT INTO strategy_state (
                    id, champion_name, experiment_id,
                    metrics, approved_by, updated_at_ms
                )
                VALUES (1, ?, ?, ?, ?, ?)
                ON CONFLICT (id) DO UPDATE SET
                    champion_name = excluded.champion_name,
                    experiment_id = excluded.experiment_id,
                    metrics = excluded.metrics,
                    approved_by = excluded.approved_by,
                    updated_at_ms = excluded.updated_at_ms
            """, (
                record["champion_name"],
                record["experiment_id"],
                json.dumps(
                    record.get("metrics", {}),
                    ensure_ascii=False, sort_keys=True, default=str,
                ),
                record["approved_by"],
                int(record["updated_at_ms"]),
            ))

    def load_champion(self) -> dict | None:
        row = self.connection.execute("""
            SELECT
                champion_name, experiment_id, metrics,
                approved_by, updated_at_ms
            FROM strategy_state
            WHERE id = 1
        """).fetchone()

        if row is None:
            return None

        return {
            "champion_name": row[0],
            "experiment_id": row[1],
            "metrics": json.loads(row[2]),
            "approved_by": row[3],
            "updated_at_ms": row[4],
        }


    def save_trade_decision(self, record: dict) -> None:
        risk = record.get("risk") or {}
        with self.connection:
            self.connection.execute("""
                INSERT INTO trade_decisions (
                    decision_id, created_at_ms, symbol, category,
                    action, confidence, horizon_minutes,
                    probability, expected_value, expected_value_lower,
                    data_time_ms, data_age_ms, model_versions, sources,
                    arguments_for, arguments_against,
                    revision_conditions, risk_approved, risk_reasons
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (decision_id) DO NOTHING
            """, (
                record["decision_id"],
                int(record["created_at_ms"]),
                record["symbol"],
                record["category"],
                record["action"],
                record["confidence"],
                int(record["horizon_minutes"]),
                str(record["probability"]),
                str(record["expected_value"]),
                str(record["expected_value_lower"]),
                record.get("data_time_ms"),
                record.get("data_age_ms"),
                json.dumps(
                    record.get("model_versions", {}),
                    ensure_ascii=False, sort_keys=True, default=str,
                ),
                json.dumps(
                    record.get("sources", []),
                    ensure_ascii=False, default=str,
                ),
                json.dumps(
                    record.get("arguments_for", []),
                    ensure_ascii=False, default=str,
                ),
                json.dumps(
                    record.get("arguments_against", []),
                    ensure_ascii=False, default=str,
                ),
                json.dumps(
                    record.get("revision_conditions", []),
                    ensure_ascii=False, default=str,
                ),
                1 if risk.get("approved") else 0,
                json.dumps(
                    risk.get("reasons", []),
                    ensure_ascii=False, default=str,
                ),
            ))

    def load_trade_decisions(self, limit: int = 100) -> list[dict]:
        rows = self.connection.execute("""
            SELECT
                decision_id, created_at_ms, symbol, category,
                action, confidence, horizon_minutes,
                probability, expected_value, expected_value_lower,
                data_time_ms, data_age_ms, model_versions, sources,
                arguments_for, arguments_against,
                revision_conditions, risk_approved, risk_reasons
            FROM trade_decisions
            ORDER BY created_at_ms DESC, decision_id DESC
            LIMIT ?
        """, (limit,)).fetchall()
        return [
            {
                "decision_id": row[0],
                "created_at_ms": row[1],
                "symbol": row[2],
                "category": row[3],
                "action": row[4],
                "confidence": row[5],
                "horizon_minutes": row[6],
                "probability": row[7],
                "expected_value": row[8],
                "expected_value_lower": row[9],
                "data_time_ms": row[10],
                "data_age_ms": row[11],
                "model_versions": json.loads(row[12]),
                "sources": json.loads(row[13]),
                "arguments_for": json.loads(row[14]),
                "arguments_against": json.loads(row[15]),
                "revision_conditions": json.loads(row[16]),
                "risk_approved": bool(row[17]),
                "risk_reasons": json.loads(row[18]),
            }
            for row in reversed(rows)
        ]

    def save_risk_check(
        self,
        decision_id: str,
        checked_at_ms: int,
        risk: dict,
        stage: str = "pretrade",
    ) -> None:
        with self.connection:
            self.connection.execute("""
                INSERT INTO risk_checks (
                    decision_id, checked_at_ms, stage, approved,
                    quantity, position_value, max_loss, reasons
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (decision_id, stage) DO UPDATE SET
                    checked_at_ms = excluded.checked_at_ms,
                    approved = excluded.approved,
                    quantity = excluded.quantity,
                    position_value = excluded.position_value,
                    max_loss = excluded.max_loss,
                    reasons = excluded.reasons
            """, (
                decision_id,
                int(checked_at_ms),
                stage,
                1 if risk.get("approved") else 0,
                str(risk.get("quantity", "0")),
                str(risk.get("position_value", "0")),
                str(risk.get("max_loss", "0")),
                json.dumps(
                    risk.get("reasons", []),
                    ensure_ascii=False, default=str,
                ),
            ))

    def load_risk_checks(
        self, decision_id: str | None = None, limit: int = 100
    ) -> list[dict]:
        if decision_id is None:
            rows = self.connection.execute("""
                SELECT decision_id, checked_at_ms, stage, approved,
                       quantity, position_value, max_loss, reasons
                FROM risk_checks
                ORDER BY checked_at_ms DESC, id DESC
                LIMIT ?
            """, (limit,)).fetchall()
        else:
            rows = self.connection.execute("""
                SELECT decision_id, checked_at_ms, stage, approved,
                       quantity, position_value, max_loss, reasons
                FROM risk_checks
                WHERE decision_id = ?
                ORDER BY checked_at_ms DESC, id DESC
                LIMIT ?
            """, (decision_id, limit)).fetchall()
        records = [
            {
                "decision_id": row[0],
                "checked_at_ms": row[1],
                "stage": row[2],
                "approved": bool(row[3]),
                "quantity": row[4],
                "position_value": row[5],
                "max_loss": row[6],
                "reasons": json.loads(row[7]),
            }
            for row in reversed(rows)
        ]
        return records


    def save_order_intent(self, record: dict) -> None:
        with self.connection:
            self.connection.execute("""
                INSERT INTO order_intents (
                    intent_id, created_at_ms, updated_at_ms, mode,
                    symbol, category, side, entry, stop, target,
                    quantity, horizon_minutes, confidence, status,
                    position_id, order_link_id, error
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (intent_id) DO NOTHING
            """, (
                record["intent_id"],
                int(record["created_at_ms"]),
                int(record["updated_at_ms"]),
                record["mode"],
                record["symbol"],
                record["category"],
                record["side"],
                record["entry"],
                record["stop"],
                record["target"],
                record["quantity"],
                int(record["horizon_minutes"]),
                record["confidence"],
                record.get("status", "pending"),
                record.get("position_id"),
                record.get("order_link_id", ""),
                record.get("error", ""),
            ))

    def _intent_row(self, row) -> dict:
        return {
            "intent_id": row[0],
            "created_at_ms": row[1],
            "updated_at_ms": row[2],
            "mode": row[3],
            "symbol": row[4],
            "category": row[5],
            "side": row[6],
            "entry": row[7],
            "stop": row[8],
            "target": row[9],
            "quantity": row[10],
            "horizon_minutes": row[11],
            "confidence": row[12],
            "status": row[13],
            "position_id": row[14],
            "order_link_id": row[15],
            "error": row[16],
        }

    def load_order_intent(self, intent_id: str) -> dict | None:
        row = self.connection.execute("""
            SELECT
                intent_id, created_at_ms, updated_at_ms, mode,
                symbol, category, side, entry, stop, target,
                quantity, horizon_minutes, confidence, status,
                position_id, order_link_id, error
            FROM order_intents
            WHERE intent_id = ?
        """, (intent_id,)).fetchone()
        return None if row is None else self._intent_row(row)

    def list_order_intents(self, limit: int = 100) -> list[dict]:
        rows = self.connection.execute("""
            SELECT
                intent_id, created_at_ms, updated_at_ms, mode,
                symbol, category, side, entry, stop, target,
                quantity, horizon_minutes, confidence, status,
                position_id, order_link_id, error
            FROM order_intents
            ORDER BY created_at_ms DESC, intent_id DESC
            LIMIT ?
        """, (limit,)).fetchall()
        return [self._intent_row(row) for row in reversed(rows)]

    def update_order_intent(self, intent_id: str, **fields) -> None:
        allowed = {
            "updated_at_ms", "status", "position_id",
            "order_link_id", "error",
        }

        if set(fields) - allowed:
            raise ValueError("Недопустимые поля order_intents")

        if not fields:
            return

        assignments = ", ".join(f"{key} = ?" for key in fields)
        values = list(fields.values()) + [intent_id]

        with self.connection:
            self.connection.execute(
                f"UPDATE order_intents SET {assignments} "
                "WHERE intent_id = ?",
                values,
            )

    def save_execution(self, record: dict) -> None:
        with self.connection:
            self.connection.execute("""
                INSERT INTO executions (
                    execution_id, intent_id, executed_at_ms,
                    price, quantity, fee, status, details
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (execution_id) DO NOTHING
            """, (
                record["execution_id"],
                record["intent_id"],
                int(record["executed_at_ms"]),
                str(record["price"]),
                str(record["quantity"]),
                str(record.get("fee", "0")),
                record.get("status", "submitted"),
                json.dumps(
                    record.get("details", {}),
                    ensure_ascii=False, sort_keys=True, default=str,
                ),
            ))

    def load_executions(
        self, intent_id: str | None = None, limit: int = 100
    ) -> list[dict]:
        if intent_id is None:
            rows = self.connection.execute("""
                SELECT execution_id, intent_id, executed_at_ms,
                       price, quantity, fee, status, details
                FROM executions
                ORDER BY executed_at_ms DESC, id DESC
                LIMIT ?
            """, (limit,)).fetchall()
        else:
            rows = self.connection.execute("""
                SELECT execution_id, intent_id, executed_at_ms,
                       price, quantity, fee, status, details
                FROM executions
                WHERE intent_id = ?
                ORDER BY executed_at_ms DESC, id DESC
                LIMIT ?
            """, (intent_id, limit)).fetchall()
        return [
            {
                "execution_id": row[0],
                "intent_id": row[1],
                "executed_at_ms": row[2],
                "price": row[3],
                "quantity": row[4],
                "fee": row[5],
                "status": row[6],
                "details": json.loads(row[7]),
            }
            for row in reversed(rows)
        ]


    def load_kill_switch(self) -> dict | None:
        row = self.connection.execute("""
            SELECT active, reason, triggered_by, updated_at_ms
            FROM kill_switch
            WHERE id = 1
        """).fetchone()
        if row is None:
            return None
        return {
            "active": bool(row[0]),
            "reason": row[1],
            "triggered_by": row[2],
            "updated_at_ms": row[3],
        }

    def save_kill_switch(
        self,
        active: bool,
        reason: str,
        triggered_by: str,
        updated_at_ms: int,
    ) -> None:
        with self.connection:
            self.connection.execute("""
                INSERT INTO kill_switch (
                    id, active, reason, triggered_by, updated_at_ms
                )
                VALUES (1, ?, ?, ?, ?)
                ON CONFLICT (id) DO UPDATE SET
                    active = excluded.active,
                    reason = excluded.reason,
                    triggered_by = excluded.triggered_by,
                    updated_at_ms = excluded.updated_at_ms
            """, (
                1 if active else 0,
                reason,
                triggered_by,
                int(updated_at_ms),
            ))

    def save_audit_log(
        self,
        event: str,
        actor: str,
        details: dict,
        created_at_ms: int,
    ) -> None:
        with self.connection:
            self.connection.execute("""
                INSERT INTO audit_log (
                    created_at_ms, event, actor, details
                )
                VALUES (?, ?, ?, ?)
            """, (
                int(created_at_ms),
                event,
                actor,
                json.dumps(
                    details, ensure_ascii=False, sort_keys=True,
                    default=str,
                ),
            ))

    def load_audit_log(self, limit: int = 100) -> list[dict]:
        rows = self.connection.execute("""
            SELECT created_at_ms, event, actor, details
            FROM audit_log
            ORDER BY created_at_ms DESC, id DESC
            LIMIT ?
        """, (limit,)).fetchall()
        return [
            {
                "created_at_ms": row[0],
                "event": row[1],
                "actor": row[2],
                "details": json.loads(row[3]),
            }
            for row in reversed(rows)
        ]


    def save_agent_report(
        self, report: dict, role: str, created_at_ms: int
    ) -> None:
        with self.connection:
            self.connection.execute("""
                INSERT INTO agent_reports (
                    report_id, role, agent_id, agent_version,
                    asset, market, created_at_ms, direction,
                    uncertainty, recommendation, payload
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (report_id) DO NOTHING
            """, (
                report["report_id"],
                role,
                report["agent_id"],
                report["agent_version"],
                report["asset"],
                report["market"],
                int(created_at_ms),
                report["direction"],
                str(report["uncertainty"]),
                report["recommendation"],
                json.dumps(
                    report, ensure_ascii=False, sort_keys=True,
                    default=str,
                ),
            ))

    def load_agent_reports(self, limit: int = 100) -> list[dict]:
        rows = self.connection.execute("""
            SELECT report_id, role, created_at_ms, payload
            FROM agent_reports
            ORDER BY created_at_ms DESC, id DESC
            LIMIT ?
        """, (limit,)).fetchall()
        return [
            {
                "report_id": row[0],
                "role": row[1],
                "created_at_ms": row[2],
                "payload": json.loads(row[3]),
            }
            for row in reversed(rows)
        ]

    def save_llm_usage(
        self,
        role: str,
        model: str,
        cost_usd: str,
        created_at_ms: int,
        day: str,
        success: bool = True,
    ) -> None:
        with self.connection:
            self.connection.execute("""
                INSERT INTO llm_usage (
                    created_at_ms, day, role, model, cost_usd, success
                )
                VALUES (?, ?, ?, ?, ?, ?)
            """, (
                int(created_at_ms),
                day,
                role,
                model,
                str(cost_usd),
                1 if success else 0,
            ))

    def llm_cost_since(self, start_ms: int) -> Decimal:
        rows = self.connection.execute("""
            SELECT cost_usd FROM llm_usage
            WHERE created_at_ms >= ?
        """, (int(start_ms),)).fetchall()
        return sum(
            (Decimal(str(row[0])) for row in rows), Decimal(0)
        )

    def load_llm_usage(self, limit: int = 100) -> list[dict]:
        rows = self.connection.execute("""
            SELECT created_at_ms, day, role, model, cost_usd, success
            FROM llm_usage
            ORDER BY created_at_ms DESC, id DESC
            LIMIT ?
        """, (limit,)).fetchall()
        return [
            {
                "created_at_ms": row[0],
                "day": row[1],
                "role": row[2],
                "model": row[3],
                "cost_usd": row[4],
                "success": bool(row[5]),
            }
            for row in reversed(rows)
        ]


    def save_data_snapshot(self, record: dict) -> None:
        with self.connection:
            self.connection.execute("""
                INSERT INTO data_snapshots (
                    snapshot_id, created_at_ms, available_at_ms,
                    symbol, category, payload
                )
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT (snapshot_id) DO NOTHING
            """, (
                record["snapshot_id"],
                int(record["created_at_ms"]),
                int(record["available_at_ms"]),
                record["symbol"],
                record["category"],
                json.dumps(
                    record.get("payload", {}),
                    ensure_ascii=False, sort_keys=True, default=str,
                ),
            ))

    def load_data_snapshots_until(
        self,
        until_ms: int,
        symbol: str | None = None,
        category: str | None = None,
        limit: int = 1000,
    ) -> list[dict]:
        clauses = ["available_at_ms <= ?"]
        params: list = [int(until_ms)]

        if symbol is not None:
            clauses.append("symbol = ?")
            params.append(symbol)

        if category is not None:
            clauses.append("category = ?")
            params.append(category)

        params.append(int(limit))
        rows = self.connection.execute(f"""
            SELECT
                snapshot_id, created_at_ms, available_at_ms,
                symbol, category, payload
            FROM data_snapshots
            WHERE {' AND '.join(clauses)}
            ORDER BY available_at_ms DESC, created_at_ms DESC,
                     snapshot_id DESC
            LIMIT ?
        """, params).fetchall()
        return [
            {
                "snapshot_id": row[0],
                "created_at_ms": row[1],
                "available_at_ms": row[2],
                "symbol": row[3],
                "category": row[4],
                "payload": json.loads(row[5]),
            }
            for row in reversed(rows)
        ]

    def save_model_version(self, record: dict) -> None:
        with self.connection:
            self.connection.execute("""
                INSERT INTO model_versions (
                    model_name, version, created_at_ms,
                    parameters, metrics
                )
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT (model_name, version) DO NOTHING
            """, (
                record["model_name"],
                record["version"],
                int(record["created_at_ms"]),
                json.dumps(
                    record.get("parameters", {}),
                    ensure_ascii=False, sort_keys=True, default=str,
                ),
                json.dumps(
                    record.get("metrics", {}),
                    ensure_ascii=False, sort_keys=True, default=str,
                ),
            ))

    def load_model_versions(self, limit: int = 100) -> list[dict]:
        rows = self.connection.execute("""
            SELECT model_name, version, created_at_ms, parameters, metrics
            FROM model_versions
            ORDER BY created_at_ms DESC, id DESC
            LIMIT ?
        """, (limit,)).fetchall()
        return [
            {
                "model_name": row[0],
                "version": row[1],
                "created_at_ms": row[2],
                "parameters": json.loads(row[3]),
                "metrics": json.loads(row[4]),
            }
            for row in reversed(rows)
        ]
