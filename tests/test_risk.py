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


IDEA = TradeIdea("BTCUSDT", "spot", "buy", D(100), D(95), D(115), 240)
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
        self.assertLessEqual(result.max_loss, D(5))
        self.assertLessEqual(result.position_value, D(200))

    def test_rejections(self):
        cases = [
            (replace(IDEA, side="sell", stop=D(105), target=D(85)), ACCOUNT),
            (replace(IDEA, horizon_minutes=241), ACCOUNT),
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

    def test_tz_limit_values_and_caps(self):
        limits = RiskLimits()
        self.assertEqual(limits.risk_per_trade, D("0.005"))
        self.assertEqual(limits.max_position_share, D("0.20"))
        self.assertEqual(limits.daily_loss_limit, D("0.02"))
        self.assertEqual(limits.weekly_loss_limit, D("0.05"))
        self.assertEqual(limits.max_drawdown_limit, D("0.10"))
        self.assertEqual(limits.max_total_exposure, D("0.30"))
        self.assertEqual(limits.max_spread, D("0.0010"))
        self.assertEqual(limits.max_slippage, D("0.0020"))
        self.assertEqual(limits.max_data_age_seconds, 10)

        for data in (
            {"risk_per_trade": 0.006},
            {"daily_loss_limit": 0.03},
            {"weekly_loss_limit": 0.06},
            {"max_position_share": 0.21},
            {"max_total_exposure": 0.31},
            {"max_spread": 0.002},
            {"max_slippage": 0.003},
            {"max_drawdown_limit": 0.11},
            {"max_data_age_seconds": 11},
        ):
            with self.subTest(data=data), self.assertRaises(ValueError):
                RiskLimits.from_config(data)

    def test_new_loss_exposure_and_cost_limits(self):
        cases = [
            (IDEA, AccountState(D(1000), weekly_pnl=D(-50))),
            (IDEA, AccountState(D(1000), peak_equity=D(1200))),
            (IDEA, AccountState(D(1000), exposure=D(300))),
            (replace(IDEA, spread_rate=D("0.0011")), ACCOUNT),
            (replace(IDEA, slippage_rate=D("0.0021")), ACCOUNT),
            (replace(IDEA, horizon_minutes=241), ACCOUNT),
        ]

        for idea, account in cases:
            with self.subTest(idea=idea, account=account):
                result = self.check(idea, account)
                self.assertFalse(result.approved)
                self.assertTrue(result.reasons)
                self.assertEqual(result.safe_action, "NO_TRADE")

        allowed = self.check(replace(IDEA, spread_rate=D("0.0010")))
        self.assertTrue(allowed.approved, allowed.reasons)
        self.assertEqual(allowed.safe_action, "NO_TRADE")

    def test_stale_data_rejected_with_safe_wait(self):
        result = self.check(replace(IDEA, data_age_ms=10_001))
        self.assertFalse(result.approved)
        self.assertIn("Устаревшие рыночные данные", result.reasons)
        self.assertEqual(result.safe_action, "WAIT")
        self.assertTrue(self.check(replace(IDEA, data_age_ms=10_000)).approved)

    def test_total_exposure_room_limits_position(self):
        result = self.check(
            IDEA, AccountState(D(1000), exposure=D(200))
        )
        self.assertTrue(result.approved, result.reasons)
        self.assertLessEqual(result.position_value, D(100))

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
