"""Тесты kill switch, audit log и уведомлений."""

import contextlib
import io
import json
import os
import tempfile
import unittest

from decimal import Decimal
from pathlib import Path
from unittest import mock

from argus import maintenance
from argus.domain import Candle
from argus.execution import execute_signals
from argus.kill_switch import (
    entry_block_reason,
    evaluate_triggers,
    is_active,
    reset,
    trigger,
)
from argus.notifications import notify, send_telegram
from argus.paper import PaperEngine
from argus.risk import AccountState, RiskLimits
from argus.storage import SQLiteRepository


D = Decimal
BASE_MS = 1_000_000_000_000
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
SIGNAL = {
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


class TestKillSwitch(unittest.TestCase):

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.database = Path(self.temp.name) / "db.sqlite3"
        self.storage = SQLiteRepository(str(self.database))

    def tearDown(self):
        self.storage.close()
        self.temp.cleanup()

    def test_manual_trigger_reset_and_audit(self):
        self.assertFalse(is_active(self.storage))

        with self.assertRaises(ValueError):
            trigger(self.storage, "unknown", "owner")
        with self.assertRaises(ValueError):
            trigger(self.storage, "manual", "")

        state = trigger(
            self.storage, "manual", "owner", now_ms=1000,
            details={"note": "остановка"},
        )
        self.assertTrue(state.active)
        self.assertEqual(state.reason, "manual")
        self.assertEqual(state.triggered_by, "owner")
        self.assertIn("Kill switch активен", entry_block_reason(self.storage))

        with self.assertRaises(ValueError):
            reset(self.storage, "owner", "no")
        with self.assertRaises(ValueError):
            reset(self.storage, "", "CONFIRM")

        cleared = reset(
            self.storage, "owner", "CONFIRM", now_ms=2000
        )
        self.assertFalse(cleared.active)
        self.assertIsNone(entry_block_reason(self.storage))

        events = [item["event"] for item in self.storage.load_audit_log()]
        self.assertIn("kill_switch_enabled", events)
        self.assertIn("kill_switch_disabled", events)
        enabled = next(
            item for item in self.storage.load_audit_log()
            if item["event"] == "kill_switch_enabled"
        )
        self.assertEqual(enabled["details"]["note"], "остановка")

    def test_automatic_loss_trigger(self):
        state = evaluate_triggers(
            self.storage,
            account=AccountState(D(1000), daily_pnl=D(-20)),
            limits=RiskLimits(),
            now_ms=1000,
        )
        self.assertTrue(state.active)
        self.assertEqual(state.reason, "loss_limit")
        self.assertEqual(state.triggered_by, "risk_engine")

    def test_connection_mismatch_and_corruption_triggers(self):
        state = evaluate_triggers(
            self.storage, last_stream_ms=0, now_ms=60_001
        )
        self.assertEqual(state.reason, "connection_lost")

        self.storage.close()
        self.storage = SQLiteRepository(
            str(Path(self.temp.name) / "db2.sqlite3")
        )
        state = evaluate_triggers(
            self.storage,
            local_positions=[{"symbol": "BTCUSDT", "qty": "1"}],
            exchange_positions=[{"symbol": "BTCUSDT", "qty": "2"}],
            now_ms=1000,
        )
        self.assertEqual(state.reason, "position_mismatch")

        self.storage.close()
        self.storage = SQLiteRepository(
            str(Path(self.temp.name) / "db3.sqlite3")
        )
        state = evaluate_triggers(
            self.storage, data_corrupted=True, now_ms=1000
        )
        self.assertEqual(state.reason, "data_corruption")

        same = evaluate_triggers(
            self.storage,
            local_positions=[{"a": 1}],
            exchange_positions=[{"a": 1}],
            last_stream_ms=1000,
            now_ms=1000,
        )
        self.assertTrue(same.active)

    def test_paper_blocks_new_entries(self):
        self.storage.save([
            Candle(
                "BTCUSDT", 60, BASE_MS,
                D(100), D(101), D(99), D(100), D(10), D(1000),
            ),
        ])
        engine = PaperEngine(self.storage, CONFIG, BASE_MS)
        trigger(self.storage, "manual", "owner", now_ms=BASE_MS)
        self.assertIsNone(engine.register_signal(SIGNAL, BASE_MS))
        self.assertEqual(engine._all_positions(), [])
        self.assertEqual(self.storage.list_order_intents(), [])

    def test_testnet_blocked_when_active(self):
        trigger(self.storage, "manual", "owner", now_ms=1000)
        client = FakeExecutionClient()
        result = execute_signals(
            [SIGNAL], {"testnet_execution": True},
            confirm=lambda prompt: "CONFIRM", client=client,
            storage=self.storage,
        )
        self.assertEqual(result[0]["status"], "rejected")
        self.assertIn("Kill switch", result[0]["error"])
        self.assertEqual(client.orders, [])

    def test_maintenance_cli(self):
        config = json.loads(
            Path("config/core.json").read_text(encoding="utf-8")
        )
        config["database"] = str(self.database)
        config_path = Path(self.temp.name) / "config.json"
        config_path.write_text(
            json.dumps(config, ensure_ascii=False), encoding="utf-8"
        )

        def run(*args):
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                code = maintenance.main([
                    "--config", str(config_path), "kill-switch", *args
                ])
            return code, json.loads(output.getvalue())

        code, status = run()
        self.assertEqual(code, 0)
        self.assertFalse(status["active"])

        code, enabled = run(
            "--action", "enable", "--reason", "manual",
            "--actor", "owner",
        )
        self.assertEqual(code, 0)
        self.assertTrue(enabled["active"])

        code, failed = run(
            "--action", "disable", "--actor", "owner",
        )
        self.assertEqual(code, 1)
        self.assertFalse(failed["ok"])

        code, disabled = run(
            "--action", "disable", "--actor", "owner",
            "--confirm", "CONFIRM",
        )
        self.assertEqual(code, 0)
        self.assertFalse(disabled["active"])


class TestNotifications(unittest.TestCase):

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.storage = SQLiteRepository(
            str(Path(self.temp.name) / "db.sqlite3")
        )

    def tearDown(self):
        self.storage.close()
        self.temp.cleanup()

    def test_disabled_and_not_configured(self):
        disabled = notify(
            self.storage, {}, "test", "message", now_ms=1000
        )
        self.assertEqual(disabled, {
            "sent": False, "reason": "disabled",
        })

        config = {"notifications": {"telegram": {
            "enabled": True, "chat_id": "123",
        }}}
        with mock.patch.dict(os.environ, {}, clear=True):
            missing = notify(
                self.storage, config, "test", "message", now_ms=2000
            )
        self.assertEqual(missing, {
            "sent": False, "reason": "not_configured",
        })

    def test_telegram_sends_and_does_not_leak_token(self):
        calls = []

        class Response:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self):
                return b"{}"

        def opener(req, timeout=5):
            calls.append((req.full_url, req.data, timeout))
            return Response()

        token = "secret-bot-token"
        config = {"notifications": {"telegram": {
            "enabled": True, "chat_id": "123", "timeout_seconds": 3,
        }}}
        with mock.patch.dict(
            os.environ, {"TELEGRAM_BOT_TOKEN": token}, clear=True
        ):
            result = notify(
                self.storage, config, "kill_switch", "manual",
                now_ms=3000, opener=opener,
            )

        self.assertEqual(result, {"sent": True, "reason": "ok"})
        self.assertEqual(len(calls), 1)
        self.assertIn(token, calls[0][0])
        self.assertEqual(calls[0][2], 3)
        self.assertIn(b"chat_id=123", calls[0][1])
        audit = self.storage.load_audit_log()
        self.assertNotIn(token, json.dumps(audit, ensure_ascii=False))

        def failing(req, timeout=5):
            raise RuntimeError(f"failed {token}")

        with mock.patch.dict(
            os.environ, {"TELEGRAM_BOT_TOKEN": token}, clear=True
        ):
            failed = notify(
                self.storage, config, "kill_switch", "manual",
                now_ms=4000, opener=failing,
            )
        self.assertEqual(failed, {
            "sent": False, "reason": "send_failed",
        })
        audit_text = json.dumps(
            self.storage.load_audit_log(), ensure_ascii=False
        )
        self.assertNotIn(token, audit_text)

    def test_send_telegram_requires_arguments(self):
        self.assertFalse(send_telegram("", "123", "x"))
        self.assertFalse(send_telegram("token", "", "x"))


if __name__ == "__main__":
    unittest.main()
