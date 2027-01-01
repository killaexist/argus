"""Тесты order_intents: уникальность intent_id и повторная обработка."""

import tempfile
import unittest

from decimal import Decimal
from pathlib import Path

from argus.domain import Candle
from argus.execution import execute_signals, order_link_id
from argus.intents import signal_intent_id
from argus.paper import PaperEngine
from argus.storage import SQLiteRepository


D = Decimal
BASE_MS = 1_000_000_000_000
STEP_MS = 3_600_000
INSTRUMENT = {
    "priceFilter": {"tickSize": "0.01"},
    "lotSizeFilter": {
        "qtyStep": "0.001",
        "minOrderQty": "0.001",
        "minNotionalValue": "5",
    },
}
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
    "paper": {
        "evaluation_interval_minutes": 60,
        "evaluation_limit": 100,
        "pending_ttl_hours": 48,
        "min_calibration_samples": 2,
    },
}


def signal():
    return {
        "symbol": "BTCUSDT",
        "category": "spot",
        "side": "buy",
        "confidence": "high",
        "entry": "100",
        "stop": "95",
        "target": "115",
        "horizon_minutes": 240,
        "funding_rate": "0",
        "risk": {"quantity": "1", "max_loss": "5"},
        "executable": True,
    }


class FakeExecutionClient:

    def __init__(self):
        self.orders = []

    def instrument(self, symbol, category):
        return INSTRUMENT

    def create_order(self, order):
        self.orders.append(order)
        return {
            "orderId": "test-1",
            "orderLinkId": order["orderLinkId"],
        }


class TestOrderIntents(unittest.TestCase):

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.storage = SQLiteRepository(
            str(Path(self.temp.name) / "db.sqlite3")
        )

    def tearDown(self):
        self.storage.close()
        self.temp.cleanup()

    def test_intent_id_stable_and_unique_by_fields(self):
        first = signal_intent_id(signal())
        second = signal_intent_id(signal())
        changed = signal_intent_id({**signal(), "entry": "101"})
        self.assertEqual(first, second)
        self.assertTrue(first.startswith("intent-"))
        self.assertNotEqual(first, changed)

    def test_paper_repeat_does_not_create_duplicate(self):
        self.storage.save([
            Candle(
                "BTCUSDT", 60, BASE_MS,
                D(100), D(101), D(99), D(100), D(10), D(1000),
            ),
        ])
        engine = PaperEngine(self.storage, CONFIG, BASE_MS)
        self.assertIsNotNone(engine.register_signal(signal(), BASE_MS))
        self.assertIsNone(engine.register_signal(signal(), BASE_MS + STEP_MS))

        positions = engine._all_positions()
        self.assertEqual(len(positions), 1)
        self.assertTrue(positions[0]["intent_id"].startswith("intent-"))

        intents = self.storage.list_order_intents()
        self.assertEqual(len(intents), 1)
        self.assertEqual(intents[0]["mode"], "paper")
        self.assertEqual(intents[0]["status"], "open")
        self.assertEqual(intents[0]["position_id"], positions[0]["id"])

        checks = self.storage.load_risk_checks(intents[0]["intent_id"])
        self.assertEqual(len(checks), 1)
        self.assertEqual(checks[0]["stage"], "preexecute")

    def test_testnet_repeat_does_not_submit_duplicate(self):
        client = FakeExecutionClient()
        config = {"testnet_execution": True}
        def confirm(prompt):
            return "CONFIRM"

        first = execute_signals(
            [signal()], config, confirm=confirm, client=client,
            storage=self.storage,
        )
        second = execute_signals(
            [signal()], config, confirm=confirm, client=client,
            storage=self.storage,
        )

        self.assertEqual(first[0]["status"], "submitted")
        self.assertEqual(second[0]["status"], "duplicate")
        self.assertEqual(len(client.orders), 1)
        self.assertEqual(len(client.orders[0]["orderLinkId"]), 30)
        self.assertEqual(
            client.orders[0]["orderLinkId"], order_link_id(signal())
        )

        intents = self.storage.list_order_intents()
        self.assertEqual(len(intents), 1)
        self.assertEqual(intents[0]["mode"], "testnet")
        self.assertEqual(intents[0]["status"], "submitted")
        self.assertEqual(
            intents[0]["order_link_id"], order_link_id(signal())
        )

        executions = self.storage.load_executions(intents[0]["intent_id"])
        self.assertEqual(len(executions), 1)
        self.assertEqual(executions[0]["status"], "submitted")

        checks = self.storage.load_risk_checks(intents[0]["intent_id"])
        self.assertEqual(len(checks), 1)
        self.assertEqual(checks[0]["stage"], "preexecute")

    def test_testnet_skipped_confirmation_creates_no_intent(self):
        client = FakeExecutionClient()
        result = execute_signals(
            [signal()], {"testnet_execution": True},
            confirm=lambda prompt: "no", client=client,
            storage=self.storage,
        )
        self.assertEqual(result[0]["status"], "skipped")
        self.assertEqual(client.orders, [])
        self.assertEqual(self.storage.list_order_intents(), [])


if __name__ == "__main__":
    unittest.main()
