"""Тесты потоковых коллекторов, стакана и WebSocket-клиента."""

import json
import tempfile
import unittest

from decimal import Decimal
from pathlib import Path

from argus.bybit import BybitCollector
from argus.domain import OrderBookUpdate
from argus.orderbook import OrderBook, OrderBookGap
from argus.storage import SQLiteRepository
from argus.stream import BybitStreamCollector
from argus.websocket import (
    OPCODE_PONG,
    FrameReader,
    WebSocketClient,
    WebSocketClosed,
    encode_frame,
)


TRADE_MESSAGE = {
    "topic": "publicTrade.BTCUSDT",
    "type": "snapshot",
    "ts": 2000,
    "data": [{
        "T": 1500,
        "s": "BTCUSDT",
        "S": "Buy",
        "v": "0.5",
        "p": "100",
        "i": "trade-1",
    }],
}

TICKER_MESSAGE = {
    "topic": "tickers.BTCUSDT",
    "ts": 3000,
    "data": {
        "symbol": "BTCUSDT",
        "lastPrice": "101",
        "bid1Price": "100.5",
        "bid1Size": "2",
        "ask1Price": "101.5",
        "ask1Size": "3",
        "volume24h": "1000",
        "turnover24h": "100000",
        "price24hPcnt": "0.02",
        "highPrice24h": "110",
        "lowPrice24h": "90",
    },
}

SNAPSHOT_MESSAGE = {
    "topic": "orderbook.50.BTCUSDT",
    "type": "snapshot",
    "ts": 1000,
    "data": {
        "s": "BTCUSDT",
        "b": [["100", "1"], ["99", "2"]],
        "a": [["101", "1"]],
        "u": 10,
    },
}


class FakeRest:

    def __init__(self):
        self.recovery_calls = []
        self.orderbook_calls = 0
        self.snapshot = BybitCollector.parse_orderbook_update(
            {
                "s": "BTCUSDT",
                "b": [["98", "5"]],
                "a": [["102", "4"]],
                "u": 50,
            },
            "BTCUSDT",
            9000,
            received_at_ms=9100,
        )

    def fetch_recent_trades(self, symbol, limit):
        self.recovery_calls.append(("trades", symbol))
        return []

    def fetch_orderbook(self, symbol, limit):
        self.recovery_calls.append(("orderbook", symbol))
        self.orderbook_calls += 1
        return self.snapshot

    def fetch_ticker(self, symbol):
        self.recovery_calls.append(("tickers", symbol))
        return BybitCollector.parse_ticker(
            TICKER_MESSAGE["data"], symbol, 9000, received_at_ms=9100
        )


class TestOrderBook(unittest.TestCase):

    def update(self, kind, update_id, bids=(), asks=()):
        return OrderBookUpdate(
            "BTCUSDT", 1000 + update_id, update_id, kind,
            tuple((Decimal(p), Decimal(s)) for p, s in bids),
            tuple((Decimal(p), Decimal(s)) for p, s in asks),
        )

    def test_snapshot_deltas_and_rebuild(self):
        book = OrderBook()
        book.apply(self.update(
            "snapshot", 10,
            bids=[("100", "1"), ("99", "2")],
            asks=[("101", "1")],
        ))
        self.assertEqual(book.best_bid(), (Decimal("100"), Decimal("1")))
        self.assertEqual(book.best_ask(), (Decimal("101"), Decimal("1")))

        book.apply(self.update(
            "delta", 11,
            bids=[("100", "0"), ("99.5", "3")],
            asks=[("101", "2"), ("102", "1")],
        ))
        self.assertEqual(book.best_bid(), (Decimal("99.5"), Decimal("3")))
        self.assertEqual(book.best_ask(), (Decimal("101"), Decimal("2")))

        book.apply(self.update(
            "snapshot", 20,
            bids=[("97", "7")],
            asks=[("103", "8")],
        ))
        self.assertNotIn(Decimal("99"), book.bids)
        self.assertEqual(book.best_bid(), (Decimal("97"), Decimal("7")))
        self.assertEqual(book.best_ask(), (Decimal("103"), Decimal("8")))

    def test_delta_gap_detected(self):
        book = OrderBook()
        book.apply(self.update("snapshot", 10, bids=[("100", "1")]))

        with self.assertRaises(OrderBookGap):
            book.apply(self.update("delta", 12, bids=[("100", "3")]))

        fresh = OrderBook()

        with self.assertRaises(OrderBookGap):
            fresh.apply(self.update("delta", 11, bids=[("100", "3")]))


class TestParsers(unittest.TestCase):

    def test_recent_trades(self):
        items = BybitCollector.parse_recent_trades(
            {
                "category": "spot",
                "symbol": "BTCUSDT",
                "list": [{
                    "execId": "e1",
                    "symbol": "BTCUSDT",
                    "price": "100.5",
                    "size": "0.25",
                    "side": "Sell",
                    "time": "1500",
                }],
            },
            "BTCUSDT",
            received_at_ms=2500,
        )

        self.assertEqual(len(items), 1)
        self.assertEqual(items[0].side, "sell")
        self.assertEqual(items[0].price, Decimal("100.5"))
        self.assertEqual(items[0].received_at_ms, 2500)

    def test_orderbook_update(self):
        item = BybitCollector.parse_orderbook_update(
            {"s": "ETHUSDT", "b": [["10", "2"]], "a": [["11", "3"]], "u": 7},
            "ETHUSDT",
            5000,
            kind="delta",
            received_at_ms=5100,
        )

        self.assertEqual(item.kind, "delta")
        self.assertEqual(item.update_id, 7)
        self.assertEqual(item.bids, ((Decimal("10"), Decimal("2")),))
        self.assertEqual(item.received_at_ms, 5100)

    def test_ticker(self):
        item = BybitCollector.parse_ticker(
            TICKER_MESSAGE["data"], "BTCUSDT", 3000, received_at_ms=3100
        )

        self.assertEqual(item.last_price, Decimal("101"))
        self.assertEqual(item.change_24h_percent, Decimal("2"))
        self.assertEqual(item.bid_price, Decimal("100.5"))
        self.assertEqual(item.received_at_ms, 3100)


class TestStreamCollector(unittest.TestCase):

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.storage = SQLiteRepository(
            str(Path(self.temp.name) / "db.sqlite3")
        )
        self.rest = FakeRest()
        self.collector = BybitStreamCollector(
            self.storage, self.rest, ["BTCUSDT"]
        )

    def tearDown(self):
        self.storage.close()
        self.temp.cleanup()

    def test_trade_message_saved_with_timestamps(self):
        counts = self.collector.handle_message(
            TRADE_MESSAGE, received_at_ms=2100
        )

        self.assertEqual(counts["trades"], 1)
        trades = self.storage.load_trades("BTCUSDT", 10)
        self.assertEqual(len(trades), 1)
        self.assertEqual(trades[0].trade_id, "trade-1")
        self.assertEqual(trades[0].side, "buy")
        self.assertEqual(trades[0].quantity, Decimal("0.5"))
        self.assertEqual(trades[0].timestamp_ms, 1500)
        self.assertEqual(trades[0].occurred_at_ms, 1500)
        self.assertEqual(trades[0].received_at_ms, 2100)
        self.assertEqual(trades[0].available_at_ms, 1500)

    def test_trade_deduplicated(self):
        self.collector.handle_message(TRADE_MESSAGE, received_at_ms=2100)
        self.collector.handle_message(TRADE_MESSAGE, received_at_ms=2200)
        self.assertEqual(len(self.storage.load_trades("BTCUSDT", 10)), 1)

    def test_ticker_message_saved(self):
        counts = self.collector.handle_message(
            TICKER_MESSAGE, received_at_ms=3100
        )

        self.assertEqual(counts["tickers"], 1)
        tickers = self.storage.load_tickers("BTCUSDT", 10)
        self.assertEqual(len(tickers), 1)
        self.assertEqual(tickers[0].last_price, Decimal("101"))
        self.assertEqual(tickers[0].received_at_ms, 3100)

    def test_orderbook_snapshot_delta_and_gap_resync(self):
        self.collector.handle_message(
            SNAPSHOT_MESSAGE, received_at_ms=1100
        )
        delta = {
            "topic": "orderbook.50.BTCUSDT",
            "type": "delta",
            "ts": 1200,
            "data": {
                "s": "BTCUSDT",
                "b": [["100", "0"]],
                "a": [["101", "4"]],
                "u": 11,
            },
        }
        self.collector.handle_message(delta, received_at_ms=1300)

        book = self.collector.books["BTCUSDT"]
        self.assertEqual(book.best_bid(), (Decimal("99"), Decimal("2")))
        self.assertEqual(book.best_ask(), (Decimal("101"), Decimal("4")))

        gap = dict(delta)
        gap["data"] = {**delta["data"], "u": 13}
        self.collector.handle_message(gap, received_at_ms=1500)

        self.assertEqual(self.rest.orderbook_calls, 1)
        self.assertEqual(book.best_bid(), (Decimal("98"), Decimal("5")))
        self.assertEqual(book.best_ask(), (Decimal("102"), Decimal("4")))
        events = self.storage.load_orderbook_events("BTCUSDT", 10)
        self.assertEqual(events[-1].update_id, 50)
        self.assertEqual(events[-1].kind, "snapshot")

    def test_frozen_symbols_ignored(self):
        counts = self.collector.handle_message({
            "topic": "publicTrade.DOGEUSDT",
            "ts": 2000,
            "data": [{
                "T": 1500, "s": "DOGEUSDT", "S": "Buy",
                "v": "10", "p": "0.1", "i": "d1",
            }],
        }, received_at_ms=2100)

        self.assertEqual(counts["trades"], 0)
        self.assertEqual(self.storage.load_trades("DOGEUSDT", 10), [])

    def test_recover_restores_gaps(self):
        result = self.collector.recover("BTCUSDT")

        self.assertEqual(result, {"trades": 0, "orderbook": 1, "tickers": 1})
        self.assertEqual(
            self.rest.recovery_calls,
            [("trades", "BTCUSDT"), ("orderbook", "BTCUSDT"),
             ("tickers", "BTCUSDT")],
        )
        self.assertEqual(
            self.collector.books["BTCUSDT"].best_bid(),
            (Decimal("98"), Decimal("5")),
        )
        self.assertEqual(len(self.storage.load_tickers("BTCUSDT", 10)), 1)
        events = self.storage.load_orderbook_events("BTCUSDT", 10)
        self.assertEqual(len(events), 1)

    def test_reconnect_recovers_and_subscribes(self):
        clock = {"now": 0}

        class FakeSocket:

            def __init__(self, messages, fail_immediately=False):
                self.messages = list(messages)
                self.fail_immediately = fail_immediately
                self.closed = False
                self.sent = []

            def send_text(self, text):
                self.sent.append(json.loads(text))

            def recv_text(self, timeout=None):
                if self.fail_immediately:
                    raise WebSocketClosed("обрыв")
                if not self.messages:
                    raise TimeoutError()
                message = self.messages.pop(0)
                clock["now"] = 100
                return json.dumps(message)

            def close(self):
                self.closed = True

        sockets = [
            FakeSocket([], fail_immediately=True),
            FakeSocket([TRADE_MESSAGE]),
        ]
        calls = []

        def connect(url):
            calls.append(url)
            return sockets[len(calls) - 1]

        sleeps = []
        self.collector.run(
            duration_seconds=10,
            max_reconnects=2,
            connect=connect,
            sleep=sleeps.append,
            clock=lambda: clock["now"],
        )

        self.assertEqual(len(calls), 2)
        self.assertEqual(len(sleeps), 1)
        self.assertTrue(all(item.closed for item in sockets))
        self.assertEqual(
            sockets[0].sent[0]["args"],
            [
                "publicTrade.BTCUSDT",
                "orderbook.50.BTCUSDT",
                "tickers.BTCUSDT",
            ],
        )
        trade_recoveries = [
            item for item in self.rest.recovery_calls if item[0] == "trades"
        ]
        self.assertEqual(len(trade_recoveries), 2)
        self.assertEqual(len(self.storage.load_trades("BTCUSDT", 10)), 1)


class FakeSocketIO:

    def __init__(self, chunks):
        self.chunks = list(chunks)
        self.sent = []
        self.timeout = None

    def recv(self, size):
        if not self.chunks:
            return b""
        return self.chunks.pop(0)

    def sendall(self, data):
        self.sent.append(data)

    def settimeout(self, timeout):
        self.timeout = timeout

    def close(self):
        pass


class TestWebSocketClient(unittest.TestCase):

    def test_frame_roundtrip_and_split(self):
        reader = FrameReader()
        frames = encode_frame(b'{"ok": true}') + encode_frame(b"long" * 100)
        collected = []

        for index in range(0, len(frames), 3):
            collected.extend(reader.feed(frames[index:index + 3]))

        self.assertEqual(len(collected), 2)
        self.assertEqual(collected[0][2], b'{"ok": true}')
        self.assertEqual(collected[1][2], b"long" * 100)

    def test_ping_fragments_and_close(self):
        chunks = [
            encode_frame(b"ping", opcode=0x9),
            encode_frame(b'{"a":', fin=False),
            encode_frame(b"1}", opcode=0x0),
        ]
        fake = FakeSocketIO(chunks)
        client = WebSocketClient("ws://example.test")
        client.socket = fake

        self.assertEqual(client.recv_text(timeout=1), '{"a":1}')
        frames = FrameReader().feed(fake.sent[0])
        self.assertEqual(frames[0][1], OPCODE_PONG)
        self.assertEqual(frames[0][2], b"ping")

        fake.chunks.append(encode_frame(b"", opcode=0x8))
        with self.assertRaises(WebSocketClosed):
            client.recv_text(timeout=1)


if __name__ == "__main__":
    unittest.main()
