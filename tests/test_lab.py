"""Тесты лаборатории стратегий: издержки, walk-forward, бенчмарки, эксперименты."""

import math
import unittest

from decimal import Decimal

from argus.backtest import run_backtest
from argus.domain import Candle
from argus.performance import trade_pnl


D = Decimal
BASE_MS = 1_000_000_000_000
STEP_MS = 14_400_000
CONFIG = {
    "paper_equity": 1000,
    "risk": {
        "risk_per_trade": 0.01,
        "max_position_share": 0.34,
        "max_open_positions": 3,
        "daily_loss_limit": 0.03,
        "monthly_loss_limit": 0.1,
        "min_reward_risk": 1.5,
        "spot_fee": 0.001,
        "linear_fee": 0.00055,
        "slippage": 0.0005,
        "min_order_value": 5,
    },
    "backtest": {
        "enabled": True,
        "interval_minutes": 240,
        "history_limit": 200,
        "min_history": 60,
        "horizon_days": 7,
        "funding_rate": 0.0001,
        "min_calibration_samples": 10,
    },
}


def make_series(category="spot", count=220):
    candles = []
    previous = D(100)

    for index in range(count):
        price = (
            D(100) + D(index) * D("0.25")
            + D(str(round(math.sin(index / 2) * 2, 4)))
        )
        candles.append(Candle(
            "BTCUSDT", 240, BASE_MS + index * STEP_MS,
            previous + D("0.05"), price + 1, price - 1, price,
            D(10 + index % 3), price * 10,
            category=category,
        ))
        previous = price

    return candles


def run_config(**backtest_options):
    config = {
        **CONFIG,
        "backtest": {**CONFIG["backtest"], **backtest_options},
    }
    return run_backtest(
        {("BTCUSDT", "spot"): make_series()}, config, D(1000)
    )


class TestBacktestCosts(unittest.TestCase):

    def test_trade_pnl_with_spread(self):
        gross, fees, funding, net = trade_pnl(
            D(100), D(110), D(1), 1, D("0.001"), D("0.0005"),
            D(0), BASE_MS, BASE_MS + STEP_MS,
            spread=D("0.001"),
        )
        self.assertEqual(gross, D(10))
        self.assertEqual(fees, D("0.525"))
        self.assertEqual(funding, D(0))
        self.assertEqual(net, gross - fees)

    def test_spread_increases_costs(self):
        base = run_config(spread_bps=0)
        spread = run_config(spread_bps=10)

        self.assertGreater(base["summary"]["trades"], 0)
        self.assertEqual(
            base["summary"]["trades"], spread["summary"]["trades"]
        )
        self.assertGreater(
            Decimal(spread["summary"]["fees"]),
            Decimal(base["summary"]["fees"]),
        )
        self.assertGreater(
            Decimal(spread["summary"]["spread"]), 0
        )
        self.assertEqual(spread["execution"]["spread_bps"], "10")

    def test_delay_and_partial_fill(self):
        base = run_config()
        delayed = run_config(
            execution_delay_bars=1, max_participation_rate=0.002
        )

        self.assertGreater(base["summary"]["trades"], 0)
        self.assertGreater(delayed["summary"]["trades"], 0)
        self.assertEqual(delayed["execution"]["delay_bars"], 1)
        self.assertEqual(
            delayed["execution"]["max_participation_rate"], "0.002"
        )
        self.assertTrue(all(
            trade["partial_fill"] for trade in delayed["trades"]
        ))
        self.assertTrue(all(
            Decimal(trade["filled_quantity"])
            <= D("10.000") * D("0.002") * D("1.2")
            for trade in delayed["trades"]
        ))
        self.assertTrue(all(
            Decimal(trade["requested_quantity"])
            > Decimal(trade["filled_quantity"])
            for trade in delayed["trades"]
        ))
        self.assertNotEqual(
            [trade["entry"] for trade in base["trades"]],
            [trade["entry"] for trade in delayed["trades"]],
        )

    def test_invalid_execution_parameters(self):
        for options in (
            {"spread_bps": -1},
            {"execution_delay_bars": -1},
            {"max_participation_rate": 0},
            {"max_participation_rate": 2},
        ):
            with self.subTest(options=options):
                with self.assertRaises(ValueError):
                    run_config(**options)

    def test_trade_start_skips_earlier_entries(self):
        candles = make_series()
        cutoff = candles[120].timestamp_ms
        result = run_backtest(
            {("BTCUSDT", "spot"): candles},
            CONFIG,
            D(1000),
            trade_start_ms=cutoff,
        )
        self.assertTrue(all(
            trade["opened_at_ms"] >= cutoff
            for trade in result["trades"]
        ))


if __name__ == "__main__":
    unittest.main()
