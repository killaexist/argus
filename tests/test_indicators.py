"""Тесты индикаторов на эталонных данных и утечки будущего."""

import unittest

from decimal import Decimal

from argus.analytics import analyze
from argus.domain import Candle
from argus.indicators import (
    adx,
    atr,
    bollinger,
    build_features,
    ema,
    macd,
    rsi,
    select_available_candles,
    sma,
    volatility_percent,
    vwap,
)


D = Decimal


def linear_candles(count=60, step=1):
    return [
        Candle(
            "TESTUSDT", 60, i * 3_600_000,
            D(1000 + i * step), D(1001 + i * step),
            D(999 + i * step), D(1000 + i * step),
            D(1), D(1000),
        )
        for i in range(count)
    ]


class TestIndicatorsReference(unittest.TestCase):

    def test_sma(self):
        self.assertEqual(
            sma([D(1), D(2), D(3), D(4), D(5)], 3), D(4)
        )
        with self.assertRaises(ValueError):
            sma([D(1), D(2)], 3)

    def test_bollinger(self):
        middle, upper, lower = bollinger(
            [D(1), D(2), D(3)], period=3
        )
        self.assertEqual(middle, D(2))
        self.assertEqual(round(upper, 6), D("3.632993"))
        self.assertEqual(round(lower, 6), D("0.367007"))

        middle, upper, lower = bollinger([D(100)] * 20)
        self.assertEqual((middle, upper, lower), (D(100), D(100), D(100)))

        with self.assertRaises(ValueError):
            bollinger([D(1)], 20)

    def test_macd(self):
        flat = [D(100)] * 60
        self.assertEqual(macd(flat), (D(0), D(0), D(0)))

        line, signal, histogram = macd([D(i) for i in range(1, 61)])
        self.assertEqual(round(line, 8), D(7))
        self.assertEqual(round(signal, 8), D(7))
        self.assertEqual(round(histogram, 8), D(0))

        curve = [D(100 + i * i) for i in range(60)]
        line, signal, histogram = macd(curve)
        self.assertEqual(round(line, 6), D("575.209749"))
        self.assertEqual(round(signal, 6), D("523.043456"))
        self.assertEqual(round(histogram, 6), D("52.166293"))

        with self.assertRaises(ValueError):
            macd([D(1)] * 10)

    def test_vwap(self):
        candles = linear_candles(3)
        self.assertEqual(vwap(candles), D(1001))

        weighted = [
            Candle(
                "T", 60, 0, D(10), D(10), D(10), D(10),
                D(1), D(10),
            ),
            Candle(
                "T", 60, 60_000, D(20), D(20), D(20), D(20),
                D(3), D(60),
            ),
        ]
        self.assertEqual(vwap(weighted), D("17.5"))
        self.assertEqual(vwap(weighted, period=1), D(20))

        with self.assertRaises(ValueError):
            vwap([])
        with self.assertRaises(ValueError):
            vwap([Candle(
                "T", 60, 0, D(10), D(10), D(10), D(10),
                D(0), D(0),
            )])

    def test_adx(self):
        self.assertEqual(adx(linear_candles(30), period=14), D(100))
        self.assertEqual(adx(linear_candles(30, 0), period=14), D(0))

        with self.assertRaises(ValueError):
            adx(linear_candles(20), period=14)

    def test_volatility(self):
        self.assertEqual(volatility_percent([D(100)] * 30), 0.0)
        value = volatility_percent(
            [D(i) for i in range(1, 61)], period=20
        )
        self.assertAlmostEqual(value, 0.2425716, places=6)

        with self.assertRaises(ValueError):
            volatility_percent([D(1)] * 5, period=20)

    def test_build_features_contains_all_indicators(self):
        candles = linear_candles(60)
        features = build_features(candles)
        closes = [candle.close for candle in candles]

        self.assertEqual(
            features["sma_20"], str(round(sma(closes, 20), 8))
        )
        self.assertEqual(
            features["macd"], str(round(macd(closes)[0], 8))
        )
        self.assertEqual(
            features["vwap_20"], str(round(vwap(candles, 20), 8))
        )
        self.assertEqual(
            features["bollinger_upper"],
            str(round(bollinger(closes)[1], 8)),
        )
        self.assertEqual(
            features["adx_14"], round(float(adx(candles)), 2)
        )
        self.assertEqual(features["trend"], "up")
        self.assertEqual(
            features["volatility_20_percent"],
            round(volatility_percent(closes), 6),
        )


class TestFutureLeakage(unittest.TestCase):

    def test_as_of_excludes_future_candles(self):
        candles = linear_candles(60)
        as_of_ms = candles[54].available_at_ms
        available = select_available_candles(candles, as_of_ms)
        self.assertEqual(len(available), 55)

        features_as_of = build_features(candles, as_of_ms=as_of_ms)
        features_prefix = build_features(candles[:55])

        self.assertEqual(features_as_of, features_prefix)
        self.assertEqual(
            analyze(candles, as_of_ms=as_of_ms),
            analyze(candles[:55]),
        )
        self.assertEqual(features_as_of["last_open_ms"],
                         candles[54].timestamp_ms)
        self.assertNotEqual(
            features_as_of["last_open_ms"],
            build_features(candles)["last_open_ms"],
        )

    def test_future_spike_does_not_change_past_features(self):
        candles = linear_candles(60)
        candles[-1] = Candle(
            "TESTUSDT", 60, candles[-1].timestamp_ms,
            D(5000), D(5001), D(4999), D(5000), D(1), D(1000),
        )
        as_of_ms = candles[54].available_at_ms
        features = build_features(candles, as_of_ms=as_of_ms)
        self.assertEqual(
            features, build_features(candles[:55])
        )

    def test_insufficient_available_history_rejected(self):
        candles = linear_candles(60)
        as_of_ms = candles[40].available_at_ms
        with self.assertRaises(ValueError):
            build_features(candles, as_of_ms=as_of_ms)

    def test_available_timestamp_fallback(self):
        candle = linear_candles(1)[0]
        self.assertEqual(candle.available_at_ms, candle.published_at_ms)
        self.assertGreater(candle.available_at_ms, candle.timestamp_ms)
        self.assertIsInstance(rsi([D(i) for i in range(16)]), Decimal)
        self.assertIsInstance(atr(linear_candles(20)), Decimal)
        self.assertIsInstance(ema([D(1)] * 20, 10), Decimal)


if __name__ == "__main__":
    unittest.main()
