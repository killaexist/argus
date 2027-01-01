"""Потоковый сбор сделок, стакана и тикеров Bybit по WebSocket + REST."""

import argparse
import json
import sys
import time

from decimal import Decimal

from .bybit import BybitCollector
from .config import load_config
from .domain import Trade
from .orderbook import OrderBook, OrderBookGap
from .policy import ACTIVE_SYMBOLS, is_active
from .storage import SQLiteRepository
from .websocket import WebSocketClient, WebSocketClosed, WebSocketError


SPOT_STREAM_URL = "wss://stream.bybit.com/v5/public/spot"
ORDERBOOK_DEPTH = 50


def _now_ms() -> int:
    return int(time.time() * 1000)


def connect_websocket(url: str) -> WebSocketClient:
    client = WebSocketClient(url, timeout=10)
    client.connect()
    return client


class BybitStreamCollector:

    def __init__(
        self,
        storage,
        rest: BybitCollector | None = None,
        symbols: list[str] | None = None,
        received_clock=_now_ms,
        url: str = SPOT_STREAM_URL,
    ):
        self.storage = storage
        self.rest = rest or BybitCollector()
        self.symbols = [
            symbol for symbol in (symbols or ACTIVE_SYMBOLS)
            if is_active(symbol, "spot")
        ]
        self.received_clock = received_clock
        self.url = url
        self.books: dict[str, OrderBook] = {
            symbol: OrderBook() for symbol in self.symbols
        }

    def subscriptions(self) -> list[str]:
        topics = []

        for symbol in self.symbols:
            topics.extend([
                f"publicTrade.{symbol}",
                f"orderbook.{ORDERBOOK_DEPTH}.{symbol}",
                f"tickers.{symbol}",
            ])

        return topics

    def subscribe_message(self) -> str:
        return json.dumps(
            {"op": "subscribe", "args": self.subscriptions()},
            separators=(",", ":"),
        )

    def recover(self, symbol: str) -> dict:
        trades = self.rest.fetch_recent_trades(symbol, 1000)
        self.storage.save_trades(trades)

        snapshot = self.rest.fetch_orderbook(symbol, ORDERBOOK_DEPTH)
        self.books[symbol].apply(snapshot)
        self.storage.save_orderbook(snapshot)

        ticker = self.rest.fetch_ticker(symbol)
        self.storage.save_tickers([ticker])

        return {
            "trades": len(trades),
            "orderbook": 1,
            "tickers": 1,
        }

    def resync_orderbook(self, symbol: str) -> None:
        snapshot = self.rest.fetch_orderbook(symbol, ORDERBOOK_DEPTH)
        self.books[symbol].apply(snapshot)
        self.storage.save_orderbook(snapshot)

    def handle_message(
        self,
        message: dict,
        received_at_ms: int | None = None,
    ) -> dict:
        received = (
            self.received_clock() if received_at_ms is None else received_at_ms
        )
        topic = str(message.get("topic") or "")
        counts = {"trades": 0, "orderbook": 0, "tickers": 0}

        if topic.startswith("publicTrade."):
            symbol = topic.split(".", 1)[1]

            if not is_active(symbol, "spot"):
                return counts

            rows = message.get("data") or []

            for row in rows:
                row_symbol = row.get("s") or symbol

                if row_symbol != symbol:
                    raise RuntimeError("Несовпадение инструмента")

                side = str(row.get("S", "")).lower()

                if side not in ("buy", "sell"):
                    raise ValueError("Некорректная сторона сделки")

                item = Trade(
                    symbol=symbol,
                    trade_id=str(row["i"]),
                    side=side,
                    price=Decimal(str(row["p"])),
                    quantity=Decimal(str(row["v"])),
                    timestamp_ms=int(row["T"]),
                    received_at_ms=received,
                )
                item.validate()
                self.storage.save_trades([item])
                counts["trades"] += 1

            return counts

        if topic.startswith("orderbook."):
            parts = topic.split(".")
            symbol = parts[-1]

            if len(parts) < 3 or not is_active(symbol, "spot"):
                return counts

            kind = str(message.get("type") or "")
            data = message.get("data") or {}
            timestamp = int(message.get("ts") or received)
            update = BybitCollector.parse_orderbook_update(
                data,
                symbol,
                timestamp,
                kind=kind,
                received_at_ms=received,
            )

            try:
                self.books[symbol].apply(update)
            except OrderBookGap:
                self.resync_orderbook(symbol)
                return counts

            self.storage.save_orderbook(update)
            counts["orderbook"] = 1
            return counts

        if topic.startswith("tickers."):
            symbol = topic.split(".", 1)[1]

            if not is_active(symbol, "spot"):
                return counts

            timestamp = int(message.get("ts") or received)
            data = message.get("data") or {}
            ticker = BybitCollector.parse_ticker(
                data,
                symbol,
                timestamp,
                received_at_ms=received,
            )
            self.storage.save_tickers([ticker])
            counts["tickers"] = 1
            return counts

        return counts

    def _recover_all(self, errors: list | None = None) -> None:
        for symbol in self.symbols:
            try:
                self.recover(symbol)
            except Exception as error:
                if errors is None:
                    raise
                errors.append(f"recover {symbol}: {error}")

    def run(
        self,
        duration_seconds: float | None = None,
        max_reconnects: int | None = 3,
        connect=None,
        sleep=time.sleep,
        clock=time.monotonic,
        error_handler=None,
    ) -> None:
        connector = connect or connect_websocket
        deadline = (
            None if duration_seconds is None else clock() + duration_seconds
        )
        reconnects = 0

        while deadline is None or clock() < deadline:
            socket_client = None

            try:
                socket_client = connector(self.url)
                socket_client.send_text(self.subscribe_message())
                self._recover_all()
                reconnects = 0

                while deadline is None or clock() < deadline:
                    remaining = (
                        None if deadline is None else max(0.1, deadline - clock())
                    )

                    try:
                        raw = socket_client.recv_text(timeout=remaining)
                    except TimeoutError:
                        if deadline is not None and clock() >= deadline:
                            break
                        continue

                    if raw is None:
                        raise WebSocketClosed("Соединение закрыто")

                    self.handle_message(json.loads(raw))

                if deadline is not None and clock() >= deadline:
                    break

            except (
                WebSocketError,
                OSError,
                ValueError,
                RuntimeError,
                json.JSONDecodeError,
            ) as error:
                reconnects += 1

                if error_handler is not None:
                    error_handler(error)

                if (
                    max_reconnects is not None
                    and reconnects > max_reconnects
                ):
                    raise

                sleep(min(2 ** reconnects, 30))

            finally:
                if socket_client is not None:
                    try:
                        socket_client.close()
                    except Exception:
                        pass


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="ARGUS CORE — потоковый сбор сделок, стакана и тикеров"
    )
    parser.add_argument("--config", default="config/core.json")
    parser.add_argument(
        "--seconds",
        type=float,
        default=None,
        help="Сколько секунд собирать поток (по умолчанию до Ctrl+C)",
    )
    parser.add_argument(
        "--symbols",
        nargs="*",
        default=None,
        help="Спотовые пары из активного списка",
    )
    parser.add_argument(
        "--max-reconnects",
        type=int,
        default=None,
        help="Лимит переподключений подряд (по умолчанию без лимита)",
    )
    args = parser.parse_args(argv)
    config = load_config(args.config)
    symbols = args.symbols or [
        symbol for symbol in config["markets"].get("spot", [])
        if is_active(symbol, "spot")
    ]
    storage = SQLiteRepository(config["database"])
    collector = BybitStreamCollector(storage, symbols=symbols)

    def report_error(error) -> None:
        print(f"[ERROR] stream: {error}", file=sys.stderr)

    try:
        collector.run(
            duration_seconds=args.seconds,
            max_reconnects=args.max_reconnects,
            error_handler=report_error,
        )
    except KeyboardInterrupt:
        pass
    finally:
        storage.close()

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
