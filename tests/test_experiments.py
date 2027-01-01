"""Тесты реестра экспериментов, множественного тестирования и champion."""

import tempfile
import unittest

from decimal import Decimal
from pathlib import Path

from argus.backtest import run_backtest
from argus.champion import (
    approve_challenger,
    current_champion,
    ensure_champion,
    list_challengers,
    propose_challenger,
    reject_challenger,
)
from argus.experiments import (
    config_fingerprint,
    data_fingerprint,
    experiment_summary,
    multiple_testing_correction,
    register_backtest_experiment,
    register_experiment,
    register_failed_experiment,
)
from argus.storage import SQLiteRepository


D = Decimal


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


class TestExperiments(unittest.TestCase):

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.storage = SQLiteRepository(
            str(Path(self.temp.name) / "db.sqlite3")
        )

    def tearDown(self):
        self.storage.close()
        self.temp.cleanup()

    def test_register_ok_and_failed(self):
        result = {
            "summary": {"trades": 3, "net_pnl": "1.5"},
            "trades": [{"x": 1}],
            "interval_minutes": 240,
            "symbols": ["spot:BTCUSDT"],
        }
        record = register_experiment(
            self.storage,
            result=result,
            config=CONFIG,
            strategy="trend_rules",
            now_ms=1000,
            parameters={"version": "v1"},
            data_version="data-1",
        )
        failed = register_failed_experiment(
            self.storage, CONFIG, "boom",
            strategy="trend_rules", now_ms=2000,
        )

        self.assertEqual(record["status"], "ok")
        self.assertEqual(record["metrics"]["summary"]["trades"], 3)
        self.assertNotIn("trades", record["metrics"])
        self.assertTrue(record["code_version"])
        self.assertEqual(failed["status"], "failed")
        self.assertEqual(failed["error"], "boom")
        self.assertEqual(self.storage.count_experiments(), 2)

        loaded = self.storage.load_experiments()
        self.assertEqual(
            [item["status"] for item in loaded],
            ["ok", "failed"],
        )
        self.assertEqual(
            loaded[0]["parameters"], {"version": "v1"}
        )

    def test_data_and_config_fingerprints(self):
        from tests.test_lab import make_series

        data = {("BTCUSDT", "spot"): make_series(count=80)}
        first = data_fingerprint(data)
        second = data_fingerprint({
            ("BTCUSDT", "spot"): list(make_series(count=80))
        })
        self.assertEqual(first, second)
        self.assertEqual(len(first), 64)
        self.assertNotEqual(
            first,
            data_fingerprint({("BTCUSDT", "spot"): make_series(count=81)}),
        )
        self.assertEqual(
            config_fingerprint(CONFIG), config_fingerprint(CONFIG)
        )
        self.assertNotEqual(
            config_fingerprint(CONFIG),
            config_fingerprint({**CONFIG, "paper_equity": 2000}),
        )

    def test_backtest_reproducibility_registered(self):
        from tests.test_lab import make_series

        data = {("BTCUSDT", "spot"): make_series(count=220)}
        first = run_backtest(data, CONFIG, D(1000))
        second = run_backtest(data, CONFIG, D(1000))
        self.assertEqual(first, second)

        one = register_backtest_experiment(
            self.storage, data, first, CONFIG, now_ms=1000
        )
        two = register_backtest_experiment(
            self.storage, data, second, CONFIG, now_ms=2000
        )
        self.assertEqual(one["data_version"], two["data_version"])
        self.assertEqual(one["config_hash"], two["config_hash"])
        self.assertEqual(one["metrics"], two["metrics"])
        self.assertEqual(one["code_version"], two["code_version"])

    def test_multiple_testing_correction(self):
        correction = multiple_testing_correction(alpha=0.05, tests_count=4)
        self.assertEqual(correction["adjusted_alpha"], 0.0125)
        self.assertEqual(correction["tests"], 4)
        zero = multiple_testing_correction(alpha=0.05, tests_count=0)
        self.assertEqual(zero["adjusted_alpha"], 0.05)

        for count in range(3):
            register_failed_experiment(
                self.storage, CONFIG, f"fail {count}",
                now_ms=1000 + count,
            )
        summary = experiment_summary(self.storage, alpha=0.05)
        self.assertEqual(summary["total"], 3)
        self.assertEqual(summary["failed"], 3)
        self.assertEqual(
            summary["multiple_testing"]["adjusted_alpha"],
            round(0.05 / 3, 8),
        )

        with self.assertRaises(ValueError):
            multiple_testing_correction(alpha=0, tests_count=1)
        with self.assertRaises(ValueError):
            multiple_testing_correction(alpha=0.05, tests_count=-1)
        with self.assertRaises(ValueError):
            multiple_testing_correction(method="unknown")


class TestChampionChallenger(unittest.TestCase):

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.storage = SQLiteRepository(
            str(Path(self.temp.name) / "db.sqlite3")
        )

    def tearDown(self):
        self.storage.close()
        self.temp.cleanup()

    def test_champion_requires_confirmation(self):
        champion = ensure_champion(
            self.storage, name="rules_v1",
            experiment_id="exp-1", metrics={"log_loss": 0.5},
            now_ms=1000,
        )
        self.assertEqual(champion["champion_name"], "rules_v1")

        proposal = propose_challenger(
            self.storage, "logistic_v1", "exp-2",
            {"log_loss": 0.4}, now_ms=2000,
        )
        self.assertEqual(proposal["status"], "pending")

        with self.assertRaises(ValueError):
            approve_challenger(
                self.storage, proposal["id"], "owner", "no", now_ms=3000
            )
        self.assertEqual(
            current_champion(self.storage)["champion_name"], "rules_v1"
        )

        with self.assertRaises(ValueError):
            approve_challenger(
                self.storage, proposal["id"], "", "CONFIRM", now_ms=3000
            )

        updated = approve_challenger(
            self.storage, proposal["id"], "owner", "CONFIRM", now_ms=3000
        )
        self.assertEqual(updated["champion_name"], "logistic_v1")
        self.assertEqual(updated["approved_by"], "owner")
        self.assertEqual(updated["metrics"]["log_loss"], 0.4)
        self.assertEqual(
            current_champion(self.storage)["experiment_id"], "exp-2"
        )

        with self.assertRaises(ValueError):
            reject_challenger(self.storage, proposal["id"])

    def test_worse_or_duplicate_proposals_rejected(self):
        ensure_champion(
            self.storage, name="rules_v1", experiment_id="exp-1",
            metrics={"log_loss": 0.5}, now_ms=1000,
        )
        with self.assertRaises(ValueError):
            propose_challenger(
                self.storage, "worse", "exp-2",
                {"log_loss": 0.6}, now_ms=2000,
            )
        with self.assertRaises(ValueError):
            propose_challenger(
                self.storage, "equal", "exp-2",
                {"log_loss": 0.5}, now_ms=2000,
            )
        with self.assertRaises(ValueError):
            propose_challenger(
                self.storage, "bad", "exp-2", {}, now_ms=2000,
            )

        proposal = propose_challenger(
            self.storage, "better", "exp-2",
            {"log_loss": 0.3}, now_ms=2000,
        )
        rejected = reject_challenger(
            self.storage, proposal["id"], reason="недостаточно данных",
            now_ms=2500,
        )
        self.assertEqual(rejected["status"], "rejected")
        self.assertEqual(
            current_champion(self.storage)["champion_name"], "rules_v1"
        )
        proposals = list_challengers(self.storage)
        self.assertEqual(len(proposals), 1)
        self.assertEqual(proposals[0]["reason"], "недостаточно данных")


if __name__ == "__main__":
    unittest.main()
