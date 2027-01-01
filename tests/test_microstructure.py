"""Тесты микроструктуры: спред, дисбаланс, CVD, проскальзывание."""

import unittest

from decimal import Decimal

from argus.domain import OrderBookUpdate, Trade
from argus.microstructure import (
    build_microstructure,
    cumulative_volume_delta,
    cvd_features,
    estimate_slippage,
    orderbook_imbalance,
    spread,
)
from argus.orderbook import OrderBook


D = Decimal


def make_trade(trade_id, side, quantity, timestamp_ms, available=None):
    return Trade(
        "BTCUSDT", trade_id, side, D(100), D(quantity), timestamp_ms,
        available_at_ms=(
            timestamp_ms if available is None else available
        ),
    )


def make_book():
    book = OrderBook()
    book.apply(OrderBookUpdate(
        "BTCUSDT", 1000, 1, "snapshot",
        ((D(100), D(3)), (D(99), D(1))),
        ((D(101), D(2)), (D(102), D(4))),
    ))
    return book


class TestMicrostructure(unittest.TestCase):

    def test_spread(self):
        result = spread(D(100), D(101))
        self.assertEqual(result["spread"], "1")
        self.assertEqual(result["spread_bps"], 99.5025)
        self.assertEqual(result["middle"], "100.5")

        self.assertEqual(
            spread(D(100), D(100))["spread_bps"], 0.0
        )
        with self.assertRaises(ValueError):
            spread(D(101), D(100))
        with self.assertRaises(ValueError):
            spread(D(0), D(1))

    def test_orderbook_imbalance(self):
        book = make_book()
        self.assertEqual(orderbook_imbalance(book, levels=1), 0.2)
        self.assertEqual(orderbook_imbalance(book, levels=2), -0.2)
        self.assertEqual(
            orderbook_imbalance(OrderBook(), levels=5), 0.0
        )
        with self.assertRaises(ValueError):
            orderbook_imbalance(book, levels=0)

    def test_cvd_and_available_filter(self):
        trades = [
            make_trade("t1", "buy", "2", 1000, available=1000),
            make_trade("t2", "sell", "0.5", 2000, available=2000),
            make_trade("t3", "buy", "1", 3000, available=5000),
        ]
        self.assertEqual(cumulative_volume_delta(trades), D("2.5"))
        self.assertEqual(
            cumulative_volume_delta(trades, as_of_ms=3000), D("1.5")
        )
        features = cvd_features(trades, as_of_ms=3000)
        self.assertEqual(features["cvd"], "1.5")
        self.assertEqual(features["buy_volume"], "2")
        self.assertEqual(features["sell_volume"], "0.5")
        self.assertEqual(features["trades"], 2)

    def test_slippage_buy_and_sell(self):
        book = make_book()
        buy = estimate_slippage(book, "buy", D(3))
        self.assertEqual(buy["average_price"], "101.33333333")
        self.assertEqual(buy["best_price"], "101")
        self.assertEqual(buy["slippage_bps"], 33.0033)

        sell = estimate_slippage(book, "sell", D(4))
        self.assertEqual(sell["average_price"], "99.75")
        self.assertEqual(sell["best_price"], "100")
        self.assertEqual(sell["slippage_bps"], 25.0)

        with self.assertRaises(ValueError):
            estimate_slippage(book, "buy", D(10))
        with self.assertRaises(ValueError):
            estimate_slippage(book, "hold", D(1))
        with self.assertRaises(ValueError):
            estimate_slippage(book, "buy", D(0))
        with self.assertRaises(ValueError):
            estimate_slippage(OrderBook(), "buy", D(1))

    def test_build_microstructure(self):
        book = make_book()
        trades = [
            make_trade("t1", "buy", "1", 1000),
            make_trade("t2", "sell", "2", 2000),
        ]
        result = build_microstructure(
            trades=trades, book=book, quantity=D("2")
        )
        self.assertEqual(result["cvd"], "-1")
        self.assertEqual(result["orderbook_imbalance"], -0.2)
        self.assertEqual(result["spread"]["spread"], "1")
        self.assertEqual(result["slippage"]["slippage_bps"], 0.0)


if __name__ == "__main__":
    unittest.main()
