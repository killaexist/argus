"""Тесты лаборатории стратегий: издержки, walk-forward, бенчмарки, эксперименты."""

import math
import unittest

from decimal import Decimal

from argus.backtest import run_backtest, run_holdout, run_walk_forward
from argus.domain import Candle
from argus.performance import (
    expected_value,
    monte_carlo,
    stress_test,
    trade_pnl,
)


D = Decimal
BASE_MS = 1_000_000_000_000
STEP_MS = 14_400_000
CONFIG = {
    "paper_equity": 1000,
    "risk": {
        "risk_per_trade": 0.005,
        "max_position_share": 0.20,
        "max_open_positions": 3,
        "daily_loss_limit": 0.02,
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
        "horizon_minutes": 240,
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


class TestExpectedValue(unittest.TestCase):

    def test_control_example(self):
        value = expected_value(D("0.55"), D("1.5"), D("1.0"), D("0.2"))
        self.assertEqual(value, D("0.175"))
        self.assertEqual(round(value, 3), D("0.175"))

        losing = expected_value(
            D("0.55"), D("1.5"), D("1.0"), D("0.4")
        )
        self.assertEqual(losing, D("-0.025"))

    def test_expected_value_validation(self):
        for args in (
            (D("-0.1"), D(1), D(1), D(0)),
            (D("0.5"), D(-1), D(1), D(0)),
            (D("0.5"), D(1), D(1), D(-0.1)),
            (D("NaN"), D(1), D(1), D(0)),
        ):
            with self.assertRaises(ValueError):
                expected_value(*args)


class TestWalkForwardHoldout(unittest.TestCase):

    def setUp(self):
        self.series = {
            ("BTCUSDT", "spot"): make_series(count=220)
        }

    def test_walk_forward_folds_are_out_of_sample(self):
        result = run_walk_forward(
            self.series, CONFIG, D(1000),
            train_bars=60, test_bars=40, step_bars=40,
        )

        self.assertGreaterEqual(len(result["folds"]), 2)
        self.assertEqual(result["config"], {
            "train_bars": 60, "test_bars": 40, "step_bars": 40,
        })

        for fold in result["folds"]:
            self.assertLessEqual(
                fold["test_start_ms"], fold["test_end_ms"]
            )
            self.assertTrue(all(
                trade["opened_at_ms"] >= fold["test_start_ms"]
                for trade in fold["trades"]
            ))

        repeated = run_walk_forward(
            self.series, CONFIG, D(1000),
            train_bars=60, test_bars=40, step_bars=40,
        )
        self.assertEqual(result, repeated)

    def test_walk_forward_insufficient_data(self):
        result = run_walk_forward(
            self.series, CONFIG, D(1000),
            train_bars=500, test_bars=500,
        )
        self.assertEqual(result["folds"], [])
        self.assertEqual(result["summary"]["trades"], 0)

        with self.assertRaises(ValueError):
            run_walk_forward(
                self.series, CONFIG, D(1000),
                train_bars=0, test_bars=10,
            )

    def test_holdout_only_tests_last_part(self):
        result = run_holdout(
            self.series, CONFIG, D(1000), holdout_ratio=0.2
        )
        split = result["split"]
        self.assertLess(split["train_end_ms"], split["test_start_ms"])
        self.assertGreater(result["summary"]["trades"], 0)
        self.assertTrue(all(
            trade["opened_at_ms"] >= split["test_start_ms"]
            for trade in result["trades"]
        ))

        repeated = run_holdout(
            self.series, CONFIG, D(1000), holdout_ratio=0.2
        )
        self.assertEqual(result, repeated)

        with self.assertRaises(ValueError):
            run_holdout(
                self.series, CONFIG, D(1000), holdout_ratio=1.0
            )
        with self.assertRaises(ValueError):
            run_holdout({}, CONFIG, D(1000))


class TestMonteCarloStress(unittest.TestCase):

    def setUp(self):
        self.trades = [
            {
                "net_pnl": "10", "gross_pnl": "11", "fees": "1",
                "funding": "0", "entry": "100", "quantity": "1",
                "closed_at_ms": BASE_MS + i, "confidence": "high",
            }
            for i in range(2)
        ] + [{
            "net_pnl": "-5", "gross_pnl": "-4", "fees": "1",
            "funding": "0", "entry": "100", "quantity": "1",
            "closed_at_ms": BASE_MS + 10, "confidence": "low",
        }]

    def test_monte_carlo_deterministic(self):
        first = monte_carlo(
            self.trades, D(1000), simulations=100, seed=7
        )
        second = monte_carlo(
            self.trades, D(1000), simulations=100, seed=7
        )
        self.assertEqual(first, second)
        self.assertEqual(first["trades_per_sim"], 3)
        self.assertLessEqual(
            Decimal(first["net_pnl"]["p05"]),
            Decimal(first["net_pnl"]["p95"]),
        )
        self.assertGreaterEqual(first["loss_probability"], 0.0)
        self.assertLessEqual(first["loss_probability"], 1.0)

        other = monte_carlo(
            self.trades, D(1000), simulations=100, seed=8
        )
        self.assertEqual(first["simulations"], other["simulations"])

    def test_monte_carlo_empty_and_validation(self):
        empty = monte_carlo([], D(1000), simulations=10)
        self.assertEqual(empty["trades_per_sim"], 0)
        self.assertEqual(empty["loss_probability"], 0.0)
        self.assertEqual(empty["ending_equity"]["p50"], "1000.00000000")

        with self.assertRaises(ValueError):
            monte_carlo(self.trades, D(1000), simulations=0)

    def test_stress_scenarios_worse_than_base(self):
        base = sum(D(trade["net_pnl"]) for trade in self.trades)
        report = stress_test(self.trades, D(1000))

        self.assertEqual(set(report), {
            "double_costs", "triple_costs",
            "wins_reversed", "gap_shock_10_percent",
        })
        for name, summary in report.items():
            self.assertLess(
                Decimal(summary["net_pnl"]), base, name
            )
        self.assertLess(
            Decimal(report["triple_costs"]["net_pnl"]),
            Decimal(report["double_costs"]["net_pnl"]),
        )
        self.assertEqual(
            stress_test([], D(1000))["double_costs"]["trades"], 0
        )


if __name__ == "__main__":
    unittest.main()


class TestBenchmarks(unittest.TestCase):

    def setUp(self):
        self.series = {
            ("BTCUSDT", "spot"): make_series(count=220),
            ("ETHUSDT", "spot"): make_series(count=220),
            ("DOGEUSDT", "spot"): make_series(count=220),
            ("BTCUSDT", "linear"): make_series(count=220, category="linear"),
        }

    def test_all_benchmarks(self):
        from argus.benchmarks import run_benchmarks

        result = run_benchmarks(self.series, CONFIG, D(1000))
        self.assertEqual(set(result["benchmarks"]), {
            "no_trade", "buy_and_hold", "simple_strategy", "no_ai",
        })
        self.assertEqual(
            result["benchmarks"]["no_trade"]["return_percent"], 0.0
        )
        self.assertEqual(len(result["ranking"]), 4)

        no_ai = result["benchmarks"]["no_ai"]
        direct = run_backtest(
            {key: value for key, value in self.series.items()
             if key[1] == "spot"},
            CONFIG,
            D(1000),
        )
        self.assertEqual(no_ai["summary"], direct["summary"])
        self.assertTrue(all(
            trade["symbol"] in ("BTCUSDT", "ETHUSDT")
            or trade["symbol"] == "BTCUSDT"
            for trade in no_ai["trades"]
        ))
        self.assertNotIn(
            "DOGEUSDT",
            {trade["symbol"] for trade in no_ai["trades"]},
        )
        self.assertNotIn(
            "linear",
            {trade["category"] for trade in no_ai["trades"]},
        )

    def test_benchmarks_empty(self):
        from argus.benchmarks import run_benchmarks

        result = run_benchmarks({}, CONFIG, D(1000))
        for name in ("no_trade", "buy_and_hold",
                     "simple_strategy", "no_ai"):
            self.assertEqual(
                result["benchmarks"][name]["summary"]["trades"], 0
            )
        self.assertEqual(len(result["ranking"]), 4)
