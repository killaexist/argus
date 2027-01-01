"""Тесты классификации режима рынка."""

import unittest

from decimal import Decimal

from argus.domain import Candle
from argus.regime import REGIMES, classify_regime, regime_details


D = Decimal


def make_candles(count=60, step=1, start=1000):
    return [
        Candle(
            "TESTUSDT", 60, i * 3_600_000,
            D(start + i * step), D(start + 1 + i * step),
            D(start - 1 + i * step), D(start + i * step),
            D(1), D(1000),
        )
        for i in range(count)
    ]


class TestRegime(unittest.TestCase):

    def test_trends_and_range(self):
        self.assertEqual(classify_regime(make_candles()), "trend_up")
        self.assertEqual(classify_regime(make_candles(step=-1)),
                         "trend_down")
        self.assertEqual(classify_regime(make_candles(step=0)), "range")
        self.assertIn(classify_regime(make_candles()), REGIMES)

    def test_high_volatility(self):
        candles = []

        for i in range(60):
            close = D(1000 + (i % 2) * 200)
            candles.append(Candle(
                "TESTUSDT", 60, i * 3_600_000,
                close, close + 10, close - 10, close,
                D(1), D(1000),
            ))

        self.assertEqual(classify_regime(candles), "high_vol")

    def test_unknown_cases(self):
        self.assertEqual(classify_regime(make_candles(49)), "unknown")
        self.assertEqual(classify_regime([]), "unknown")

        gapped = make_candles(60)
        del gapped[10]
        self.assertEqual(classify_regime(gapped), "unknown")
        self.assertEqual(
            classify_regime(make_candles(60), minimum_candles=61),
            "unknown",
        )

    def test_as_of_excludes_future(self):
        candles = make_candles(60)
        future = []

        for i in range(60, 70):
            close = D(1000 + (i % 2) * 500)
            future.append(Candle(
                "TESTUSDT", 60, i * 3_600_000,
                close, close + 10, close - 10, close,
                D(1), D(1000),
            ))

        as_of = candles[54].available_at_ms
        self.assertEqual(
            classify_regime(candles + future, as_of_ms=as_of),
            classify_regime(candles[:55]),
        )

    def test_regime_details(self):
        details = regime_details(make_candles())
        self.assertEqual(details["regime"], "trend_up")
        self.assertIn("volatility_20_percent", details)
        self.assertIn("atr_percent", details)
        self.assertIn("ema_20", details)
        self.assertIn("ema_50", details)
        self.assertEqual(
            regime_details(make_candles(10)), {"regime": "unknown"}
        )


if __name__ == "__main__":
    unittest.main()
