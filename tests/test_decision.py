"""Тесты Decision Engine: варианты решений, EV, свежесть и отчёт."""

import tempfile
import unittest

from decimal import Decimal
from pathlib import Path

from argus.decision import (
    ACTIONS,
    DecisionRequest,
    confidence_from_probability,
    decide,
    persist_decision,
)
from argus.risk import AccountState, RiskLimits, TradeIdea
from argus.storage import SQLiteRepository


D = Decimal
IDEA = TradeIdea("BTCUSDT", "spot", "buy", D(100), D(95), D(115), 240)
ACCOUNT = AccountState(D(1000))


def request(**overrides):
    base = {
        "symbol": "BTCUSDT",
        "category": "spot",
        "p_win": D("0.55"),
        "avg_win": D("1.5"),
        "avg_loss": D("1.0"),
        "costs": D("0.2"),
        "uncertainty": D("0"),
        "data_time_ms": 1_000_000,
        "now_ms": 1_005_000,
        "idea": IDEA,
        "model_versions": {
            "rules": "1.0", "logistic": "1.0", "lightgbm": "1.0",
        },
        "sources": ("candles:BTCUSDT", "features:rsi"),
        "arguments_for": ("trend up",),
        "arguments_against": ("high volatility",),
    }
    base.update(overrides)
    return DecisionRequest(**base)


class TestDecisionEngine(unittest.TestCase):

    def test_control_ev_example_buy(self):
        result = decide(request(), ACCOUNT, RiskLimits())
        self.assertEqual(result.action, "BUY")
        self.assertEqual(result.expected_value, D("0.175"))
        self.assertEqual(result.expected_value_lower, D("0.175"))
        self.assertEqual(result.confidence, "medium")
        self.assertTrue(result.risk.approved)
        self.assertEqual(result.horizon_minutes, 240)

        data = result.to_dict()
        for key in (
            "arguments_for", "arguments_against", "sources",
            "model_versions", "revision_conditions",
            "data_time_ms", "expected_value_lower",
        ):
            self.assertIn(key, data)
        self.assertTrue(data["arguments_for"])
        self.assertTrue(data["arguments_against"])
        self.assertTrue(data["revision_conditions"])
        self.assertEqual(data["data_time_ms"], 1_000_000)
        self.assertEqual(data["model_versions"]["rules"], "1.0")
        self.assertIn("candles:BTCUSDT", data["sources"])

    def test_negative_ev_blocks_entry(self):
        result = decide(request(costs=D("0.4")), ACCOUNT, RiskLimits())
        self.assertEqual(result.action, "NO_TRADE")
        self.assertEqual(result.expected_value, D("-0.025"))
        self.assertIn("Нижняя оценка EV не выше нуля", result.reasons[0])

    def test_uncertainty_lower_bound_blocks_entry(self):
        result = decide(
            request(uncertainty=D("0.1")), ACCOUNT, RiskLimits()
        )
        self.assertEqual(result.action, "NO_TRADE")
        self.assertLessEqual(result.expected_value_lower, D(0))
        positive = decide(
            request(uncertainty=D("0.05")), ACCOUNT, RiskLimits()
        )
        self.assertEqual(positive.action, "BUY")
        self.assertGreater(positive.expected_value_lower, D(0))

    def test_stale_data_wait_and_boundary(self):
        stale = decide(
            request(now_ms=1_010_001), ACCOUNT, RiskLimits()
        )
        self.assertEqual(stale.action, "WAIT")
        self.assertEqual(stale.data_age_ms, 10_001)
        self.assertEqual(stale.safe_action, "WAIT")

        fresh = decide(
            request(now_ms=1_010_000), ACCOUNT, RiskLimits()
        )
        self.assertEqual(fresh.action, "BUY")

        missing = decide(
            request(data_time_ms=None), ACCOUNT, RiskLimits()
        )
        self.assertEqual(missing.action, "WAIT")

    def test_risk_rejection_returns_no_trade_and_report(self):
        result = decide(
            request(spread_rate=D("0.0015")), ACCOUNT, RiskLimits()
        )
        self.assertEqual(result.action, "NO_TRADE")
        self.assertFalse(result.risk.approved)
        self.assertIn("Спред выше лимита", result.reasons)

        horizon = decide(
            request(horizon_minutes=241), ACCOUNT, RiskLimits()
        )
        self.assertEqual(horizon.action, "NO_TRADE")

    def test_existing_position_actions(self):
        self.assertEqual(
            decide(request(has_position=True), ACCOUNT).action, "HOLD"
        )
        self.assertEqual(
            decide(
                request(has_position=True, reduce_requested=True),
                ACCOUNT,
            ).action,
            "REDUCE",
        )
        self.assertEqual(
            decide(
                request(has_position=True, sell_requested=True),
                ACCOUNT,
            ).action,
            "SELL",
        )
        self.assertEqual(
            decide(
                request(has_position=True, exit_signal=True),
                ACCOUNT,
            ).action,
            "EXIT",
        )
        self.assertEqual(
            decide(
                request(has_position=True, category="linear"),
                ACCOUNT,
            ).action,
            "NO_TRADE",
        )
        self.assertEqual(
            decide(request(sell_requested=True), ACCOUNT).action,
            "NO_TRADE",
        )

    def test_actions_and_confidence_levels(self):
        self.assertEqual(set(ACTIONS), {
            "BUY", "SELL", "HOLD", "REDUCE",
            "EXIT", "WAIT", "NO_TRADE",
        })
        self.assertEqual(confidence_from_probability(0.7), "high")
        self.assertEqual(confidence_from_probability(0.55), "medium")
        self.assertEqual(confidence_from_probability(0.5), "low")
        self.assertEqual(
            confidence_from_probability(0.7, 0.2), "low"
        )

    def test_invalid_inputs_are_safe_no_trade(self):
        for overrides in (
            {"p_win": D("1.5")},
            {"costs": D("-1")},
            {"uncertainty": D("1.1")},
            {"avg_win": D("NaN")},
            {"spread_rate": D("-0.1")},
        ):
            with self.subTest(overrides=overrides):
                result = decide(
                    request(**overrides), ACCOUNT, RiskLimits()
                )
                self.assertEqual(result.action, "NO_TRADE")
                self.assertTrue(result.reasons)

    def test_unknown_risk_parameters_rejected(self):
        with self.assertRaises(ValueError):
            RiskLimits.from_config({"unknown": 1})


class TestDecisionPersistence(unittest.TestCase):

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.storage = SQLiteRepository(
            str(Path(self.temp.name) / "db.sqlite3")
        )

    def tearDown(self):
        self.storage.close()
        self.temp.cleanup()

    def test_persist_decision_and_risk_check_idempotent(self):
        decision = decide(request(), ACCOUNT, RiskLimits())
        persist_decision(self.storage, decision, checked_at_ms=1_005_000)
        persist_decision(self.storage, decision, checked_at_ms=1_006_000)

        loaded = self.storage.load_trade_decisions()
        self.assertEqual(len(loaded), 1)
        self.assertEqual(loaded[0]["action"], "BUY")
        self.assertEqual(loaded[0]["model_versions"]["rules"], "1.0")
        self.assertTrue(loaded[0]["risk_approved"])
        self.assertEqual(loaded[0]["horizon_minutes"], 240)

        checks = self.storage.load_risk_checks(decision.decision_id)
        self.assertEqual(len(checks), 1)
        self.assertEqual(checks[0]["stage"], "pretrade")
        self.assertTrue(checks[0]["approved"])

    def test_rejected_decision_persisted(self):
        decision = decide(
            request(costs=D("0.4")), ACCOUNT, RiskLimits()
        )
        persist_decision(self.storage, decision)
        loaded = self.storage.load_trade_decisions()
        self.assertEqual(loaded[0]["action"], "NO_TRADE")
        self.assertTrue(loaded[0]["arguments_against"])
        self.assertTrue(loaded[0]["risk_approved"])
        checks = self.storage.load_risk_checks(loaded[0]["decision_id"])
        self.assertEqual(len(checks), 1)
        self.assertTrue(checks[0]["approved"])


if __name__ == "__main__":
    unittest.main()
