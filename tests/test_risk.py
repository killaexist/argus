"""Тесты признаков и риск-движка."""

import unittest

from dataclasses import replace
from decimal import Decimal

from argus.domain import Candle
from argus.indicators import atr, build_features, ema, rsi
from argus.risk import AccountState, RiskLimits, TradeIdea, evaluate


D = Decimal


def candles(count: int, step: int = 1) -> list[Candle]:
    return [
        Candle(
            "TESTUSDT", 60, i * 3_600_000,
            D(1000 + i * step), D(1001 + i * step),
            D(999 + i * step), D(1000 + i * step),
            D(1), D(1000),
        )
        for i in range(count)
    ]


IDEA = TradeIdea("BTCUSDT", "spot", "buy", D(100), D(95), D(115), 7)
ACCOUNT = AccountState(D(1000))


class TestIndicators(unittest.TestCase):

    def test_values(self):
        self.assertEqual(ema([D(5)] * 30, 20), D(5))
        self.assertEqual(rsi([D(i) for i in range(30)]), D(100))
        self.assertEqual(rsi([D(5)] * 30), D(50))
        self.assertEqual(atr(candles(30, 0)), D(2))

    def test_trend(self):
        self.assertEqual(build_features(candles(60))["trend"], "up")
        self.assertEqual(build_features(candles(60, -1))["trend"], "down")
        self.assertEqual(build_features(candles(60, 0))["trend"], "flat")

    def test_gap_and_short_history_rejected(self):
        series = candles(60)
        del series[5]

        with self.assertRaises(ValueError):
            build_features(series)

        with self.assertRaises(ValueError):
            build_features(candles(49))


class TestRisk(unittest.TestCase):

    def check(self, idea=IDEA, account=ACCOUNT):
        return evaluate(idea, account, RiskLimits())

    def test_approved_within_limits(self):
        result = self.check()

        self.assertTrue(result.approved, result.reasons)
        self.assertLessEqual(result.max_loss, D(10))
        self.assertLessEqual(result.position_value, D(340))

    def test_rejections(self):
        cases = [
            (replace(IDEA, side="sell", stop=D(105), target=D(85)), ACCOUNT),
            (replace(IDEA, horizon_days=15), ACCOUNT),
            (replace(IDEA, stop=D(105)), ACCOUNT),
            (replace(IDEA, target=D("100.2")), ACCOUNT),
            (IDEA, AccountState(D(1000), open_positions=3)),
            (IDEA, AccountState(D(1000), daily_pnl=D(-30))),
            (IDEA, AccountState(D(1000), monthly_pnl=D(-100))),
            (IDEA, AccountState(D(1000), exposure=D(1000))),
            (IDEA, AccountState(D(10))),
            (replace(IDEA, entry=D("NaN")), ACCOUNT),
        ]

        for idea, account in cases:
            with self.subTest(idea=idea, account=account):
                self.assertFalse(self.check(idea, account).approved)

    def test_derivatives_and_other_symbols_rejected(self):
        linear = TradeIdea(
            "BTCUSDT", "linear", "sell", D(100), D(105), D(85), 14
        )
        alien = replace(IDEA, symbol="DOGEUSDT")
        sell = replace(IDEA, side="sell", stop=D(105), target=D(85))

        for idea in (linear, alien, sell):
            with self.subTest(idea=idea):
                result = self.check(idea)
                self.assertFalse(result.approved)
                self.assertTrue(result.reasons)

    def test_config_cannot_weaken_limits(self):
        for data in (
            {"risk_per_trade": 0.5},
            {"spot_fee": 0},
            {"max_open_positions": 50},
            {"unknown": 1},
        ):
            with self.subTest(data=data), self.assertRaises(ValueError):
                RiskLimits.from_config(data)


if __name__ == "__main__":
    unittest.main()
