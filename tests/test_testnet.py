"""Тесты подписи и исполнения testnet без сетевых вызовов."""

import hashlib
import hmac
import io
import json
import os
import tempfile
import unittest

from pathlib import Path
from unittest import mock

from argus.bybit_auth import BybitTestnetClient, load_env
from argus.execution import build_order, execute_signals, order_link_id


INSTRUMENT = {
    "priceFilter": {"tickSize": "0.01"},
    "lotSizeFilter": {
        "qtyStep": "0.001",
        "minOrderQty": "0.001",
        "minNotionalValue": "5",
    },
}

SIGNAL = {
    "symbol": "SOLUSDT",
    "category": "spot",
    "side": "buy",
    "entry": "60.629",
    "stop": "59.5",
    "target": "63.42",
    "horizon_minutes": 240,
    "confidence": "low",
    "risk": {"quantity": "5.600309", "max_loss": "7.28"},
    "executable": True,
}


class TestAuth(unittest.TestCase):

    def test_env_loading(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / ".env"
            path.write_text(
                "# comment\nexport TEST_ARGUS_KEY='secret value'\n"
                "TEST_ARGUS_OTHER=abc\n",
                encoding="utf-8",
            )

            with mock.patch.dict(os.environ, {}, clear=True):
                loaded = load_env(str(path))
                self.assertEqual(os.environ["TEST_ARGUS_KEY"], "secret value")
                self.assertEqual(os.environ["TEST_ARGUS_OTHER"], "abc")
                self.assertEqual(loaded["TEST_ARGUS_OTHER"], "abc")

    def test_signature(self):
        client = BybitTestnetClient("key", "secret")
        timestamp = "1000"
        payload = "accountType=UNIFIED"
        expected = hmac.new(
            b"secret",
            (timestamp + "key" + "5000" + payload).encode(),
            hashlib.sha256,
        ).hexdigest()

        self.assertEqual(client.signature(timestamp, payload), expected)

    def test_signed_get_request(self):
        client = BybitTestnetClient("key", "secret", timeout=1)
        response = io.BytesIO(json.dumps({
            "retCode": 0,
            "result": {"list": []},
        }).encode())

        with mock.patch("argus.bybit_auth.urlopen", return_value=response) as call:
            client.wallet_balance()

        request = call.call_args.args[0]
        headers = {key.lower(): value for key, value in request.header_items()}
        self.assertIn("api-testnet.bybit.com", request.full_url)
        self.assertIn("accountType=UNIFIED", request.full_url)
        self.assertEqual(headers["x-bapi-api-key"], "key")
        self.assertEqual(len(headers["x-bapi-sign"]), 64)
        self.assertNotIn("secret", request.full_url)

    def test_generic_credentials_require_testnet_flag(self):
        env = {
            "BYBIT_API_KEY": "key",
            "BYBIT_API_SECRET": "secret",
            "BYBIT_TESTNET": "true",
        }

        with mock.patch.dict(os.environ, env, clear=True):
            client = BybitTestnetClient()
            self.assertEqual(client.api_key, "key")

        env.pop("BYBIT_TESTNET")
        with mock.patch.dict(os.environ, env, clear=True):
            with self.assertRaises(RuntimeError):
                BybitTestnetClient()

    def test_from_env_file_does_not_export_keys(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / ".env"
            path.write_text(
                "BYBIT_TESTNET_API_KEY=file-key\n"
                "BYBIT_TESTNET_API_SECRET=file-secret\n",
                encoding="utf-8",
            )

            with mock.patch.dict(os.environ, {"PATH": "/bin"}, clear=True):
                client = BybitTestnetClient.from_env_file(str(path))

                self.assertEqual(client.api_key, "file-key")
                self.assertEqual(client.api_secret, "file-secret")
                self.assertNotIn("BYBIT_TESTNET_API_KEY", os.environ)
                self.assertNotIn("BYBIT_TESTNET_API_SECRET", os.environ)

    def test_from_env_file_missing_keys(self):
        with tempfile.TemporaryDirectory() as directory:
            with mock.patch.dict(os.environ, {}, clear=True):
                with self.assertRaises(RuntimeError):
                    BybitTestnetClient.from_env_file(str(Path(directory) / ".env"))

    def test_leverage_guard(self):
        client = BybitTestnetClient("key", "secret")

        with self.assertRaises(ValueError):
            client.set_leverage("BTCUSDT", 2)


class FakeExecutionClient:

    def __init__(self):
        self.leverage_calls = []
        self.orders = []

    def instrument(self, symbol, category):
        return INSTRUMENT

    def set_leverage(self, symbol, leverage=1):
        self.leverage_calls.append((symbol, leverage))
        return {}

    def create_order(self, order):
        self.orders.append(order)
        return {"orderId": "test-1", "orderLinkId": order["orderLinkId"]}


class TestExecution(unittest.TestCase):

    def test_build_order_quantizes(self):
        order = build_order(SIGNAL, INSTRUMENT)

        self.assertEqual(order["price"], "60.62")
        self.assertEqual(order["qty"], "5.6")
        self.assertEqual(order["side"], "Buy")
        self.assertEqual(order["orderType"], "Limit")
        self.assertEqual(order["orderLinkId"], order_link_id(SIGNAL))
        self.assertLessEqual(len(order["orderLinkId"]), 36)

    def test_min_notional_rejected(self):
        tiny = dict(SIGNAL)
        tiny["risk"] = {"quantity": "0.001"}

        with self.assertRaises(ValueError):
            build_order(tiny, INSTRUMENT)

    def test_confirm_submits(self):
        client = FakeExecutionClient()
        results = execute_signals(
            [SIGNAL], {"testnet_execution": True},
            confirm=lambda prompt: "CONFIRM", client=client,
        )

        self.assertEqual(results[0]["status"], "submitted")
        self.assertEqual(results[0]["orderId"], "test-1")
        self.assertEqual(len(client.orders), 1)
        self.assertEqual(client.leverage_calls, [])

    def test_linear_rejected(self):
        client = FakeExecutionClient()
        linear = dict(SIGNAL, category="linear", side="sell")
        results = execute_signals(
            [linear], {"testnet_execution": True},
            confirm=lambda prompt: "CONFIRM", client=client,
        )

        self.assertEqual(results[0]["status"], "rejected")
        self.assertIn("заморожены", results[0]["error"])
        self.assertEqual(client.orders, [])
        self.assertEqual(client.leverage_calls, [])

        with self.assertRaises(ValueError):
            build_order(linear, INSTRUMENT)

    def test_alien_symbol_and_sell_rejected(self):
        client = FakeExecutionClient()

        for change in (
            {"symbol": "DOGEUSDT"},
            {"side": "sell"},
        ):
            with self.subTest(change=change):
                results = execute_signals(
                    [dict(SIGNAL, **change)],
                    {"testnet_execution": True},
                    confirm=lambda prompt: "CONFIRM",
                    client=client,
                )
                self.assertEqual(results[0]["status"], "rejected")

        self.assertEqual(client.orders, [])

    def test_client_rejects_linear_order(self):
        client = BybitTestnetClient("key", "secret")

        with self.assertRaises(ValueError):
            client.create_order({
                "category": "linear",
                "symbol": "BTCUSDT",
                "side": "Buy",
                "orderType": "Limit",
                "qty": "1",
                "price": "100",
                "timeInForce": "GTC",
                "orderLinkId": "argus-test",
            })

    def test_no_confirm_skips(self):
        client = FakeExecutionClient()
        results = execute_signals(
            [SIGNAL], {"testnet_execution": True},
            confirm=lambda prompt: "no", client=client,
        )

        self.assertEqual(results[0]["status"], "skipped")
        self.assertEqual(client.orders, [])

    def test_disabled_config_rejected(self):
        with self.assertRaises(RuntimeError):
            execute_signals(
                [SIGNAL], {"testnet_execution": False},
                confirm=lambda prompt: "CONFIRM",
                client=FakeExecutionClient(),
            )


if __name__ == "__main__":
    unittest.main()
