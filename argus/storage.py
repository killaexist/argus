"""Локальное хранилище с заменяемым интерфейсом."""

import sqlite3

from decimal import Decimal
from pathlib import Path
from typing import Protocol

from .domain import Candle


class MarketRepository(Protocol):
    def save(self, candles: list[Candle]) -> None:
        ...

    def load(
        self,
        symbol: str,
        interval: int,
        limit: int,
    ) -> list[Candle]:
        ...


class SQLiteRepository:

    def __init__(self, path: str):
        file = Path(path)
        file.parent.mkdir(parents=True, exist_ok=True)

        self.connection = sqlite3.connect(file)

        self.connection.execute("PRAGMA journal_mode=WAL")
        self.connection.execute("PRAGMA synchronous=FULL")

        self.connection.execute("""
            CREATE TABLE IF NOT EXISTS candles (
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
                    symbol,
                    interval,
                    timestamp_ms
                )
            )
        """)

        self.connection.commit()

    def save(self, candles: list[Candle]) -> None:

        for candle in candles:
            candle.validate()

        rows = [
            (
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
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (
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
                turnover
            FROM candles
            WHERE symbol = ? AND interval = ?
            ORDER BY timestamp_ms DESC
            LIMIT ?
        """, (symbol, interval, limit)).fetchall()

        return [
            Candle(
                row[0],
                row[1],
                row[2],
                *[Decimal(value) for value in row[3:]],
            )
            for row in reversed(rows)
        ]

    def close(self) -> None:
        self.connection.close()
