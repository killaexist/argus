"""Тесты веб-интерфейса без сетевых вызовов."""

import json
import subprocess
import tempfile
import threading
import time
import unittest

from http.client import HTTPConnection
from pathlib import Path
from unittest import mock

from argus.web import create_server


SIGNAL = {
    "symbol": "SOLUSDT",
    "category": "spot",
    "side": "buy",
    "entry": "60.629",
    "stop": "59.5",
    "target": "63.42",
    "horizon_days": 4,
    "confidence": "low",
    "risk": {"quantity": "5.600309", "max_loss": "7.28"},
    "executable": True,
}

INSTRUMENT = {
    "priceFilter": {"tickSize": "0.01"},
    "lotSizeFilter": {
        "qtyStep": "0.001",
        "minOrderQty": "0.001",
        "minNotionalValue": "5",
    },
}


class FakeClient:

    def __init__(self):
        self.orders = []
        self.leverage_calls = []

    def api_info(self):
        return {"readOnly": 0}

    def wallet_balance(self):
        return {"list": [{"coin": [{
            "coin": "USDT",
            "walletBalance": "60000",
            "availableBalance": "59000",
        }]}]}

    def coins_balance(self, account_type, coins=None):
        if account_type == "UNIFIED":
            return {"balance": [
                {"coin": coin, "transferBalance": "59000"} for coin in coins
            ]}

        return {"balance": [
            {"coin": "EUR", "walletBalance": "25", "transferBalance": "25"},
        ]}

    def convert_coins(self, account_type, side):
        return {"coins": [{"coin": "EUR", "coinType": "fiat"}]}

    def instrument(self, symbol, category):
        return INSTRUMENT

    def set_leverage(self, symbol, leverage=1):
        self.leverage_calls.append((symbol, leverage))
        return {}

    def create_order(self, order):
        self.orders.append(order)
        return {"orderId": "web-1", "orderLinkId": order["orderLinkId"]}


class TestWeb(unittest.TestCase):

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        config = json.loads((Path(__file__).parents[1] / "config/core.json").read_text(
            encoding="utf-8"
        ))
        config["testnet_execution"] = True
        self.config_path = root / "core.json"
        self.config_path.write_text(json.dumps(config), encoding="utf-8")
        self.client = FakeClient()
        self.server = create_server(
            self.temp.name,
            0,
            config_path=str(self.config_path),
            client_factory=lambda: self.client,
        )
        self.thread = threading.Thread(target=self.server.serve_forever)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()
        self.temp.cleanup()

    def request(self, method, path, body=None, headers=None):
        connection = HTTPConnection(*self.server.server_address, timeout=5)
        payload = None if body is None else json.dumps(body)
        try:
            connection.request(method, path, body=payload, headers=headers or {})
            response = connection.getresponse()
            raw = response.read()
            content_type = response.getheader("Content-Type", "")
            data = json.loads(raw) if "json" in content_type else raw
            return response.status, data
        finally:
            connection.close()

    def get(self, path, headers=None):
        return self.request("GET", path, headers=headers)

    def post(self, path, body=None, secure=True, origin=None):
        port = self.server.server_address[1]
        headers = {"Content-Type": "application/json"}

        if secure:
            status, session = self.get("/api/session")
            self.assertEqual(status, 200)
            headers["X-CSRF-Token"] = session["csrf_token"]
            headers["Origin"] = origin or f"http://127.0.0.1:{port}"

        return self.request("POST", path, body or {}, headers)

    def write(self, name, text):
        (Path(self.temp.name) / name).write_text(text, encoding="utf-8")

    def write_signal_report(self):
        self.write("market_1.json", json.dumps({
            "generated_at": "2026-01-01T00:00:00+00:00",
            "agents": {"signals": [SIGNAL]},
        }))

    def wait_for_job(self):
        for _ in range(100):
            status, session = self.get("/api/session")
            self.assertEqual(status, 200)

            if session["job"]["status"] != "running":
                return session["job"]

            time.sleep(0.01)

        self.fail("Анализ не завершился")

    def test_no_reports(self):
        self.assertEqual(self.get("/api/report")[0], 404)

    def test_latest_valid_report(self):
        self.write("market_1.json", json.dumps({"id": 1}))
        self.write("market_2.json", json.dumps({"id": 2}))
        self.write("market_3.json", "{")
        status, body = self.get("/api/report")

        self.assertEqual(status, 200)
        self.assertEqual(body, {"id": 2})

    def test_static_and_unknown_paths(self):
        for path in ("/", "/app.js", "/style.css"):
            self.assertEqual(self.get(path)[0], 200)

        self.assertEqual(self.get("/../.env")[0], 404)
        self.assertEqual(self.get("/.env")[0], 404)

    def test_foreign_host_rejected(self):
        self.assertEqual(
            self.get("/api/report", {"Host": "evil.example"})[0], 403
        )

    def test_post_requires_csrf_and_origin(self):
        self.assertEqual(self.post("/api/analysis", secure=False)[0], 403)
        self.assertEqual(self.post(
            "/api/analysis", origin="https://evil.example"
        )[0], 403)

    def test_post_requires_json(self):
        status, session = self.get("/api/session")
        port = self.server.server_address[1]
        headers = {
            "X-CSRF-Token": session["csrf_token"],
            "Origin": f"http://127.0.0.1:{port}",
            "Content-Type": "application/x-www-form-urlencoded",
        }
        self.assertEqual(self.request(
            "POST", "/api/analysis", {}, headers
        )[0], 415)

    def test_analysis_runs_in_background(self):
        completed = subprocess.CompletedProcess([], 0, "report saved", "")

        with mock.patch("argus.web.subprocess.run", return_value=completed) as run:
            status, job = self.post("/api/analysis", {
                "offline": True,
                "no_agents": True,
            })
            self.assertEqual(status, 202)
            self.assertIn(job["status"], ("running", "done"))
            job = self.wait_for_job()

        self.assertEqual(job["status"], "done")
        self.assertEqual(job["output"], "report saved")
        command = run.call_args.args[0]
        self.assertIn("--offline", command)
        self.assertIn("--no-agents", command)
        self.assertNotIn("--testnet-execute", command)

    def test_concurrent_analysis_rejected(self):
        started = threading.Event()
        release = threading.Event()
        completed = subprocess.CompletedProcess([], 0, "ok", "")

        def blocking_run(*args, **kwargs):
            started.set()
            release.wait(2)
            return completed

        with mock.patch("argus.web.subprocess.run", side_effect=blocking_run):
            try:
                self.assertEqual(self.post("/api/analysis")[0], 202)
                self.assertTrue(started.wait(1))
                self.assertEqual(self.post("/api/analysis")[0], 409)
            finally:
                release.set()

            self.assertEqual(self.wait_for_job()["status"], "done")

    def test_testnet_status(self):
        status, data = self.get("/api/testnet/status")

        self.assertEqual(status, 200)
        self.assertEqual(data["balances"][0]["coin"], "USDT")
        self.assertEqual(data["balances"][0]["walletBalance"], "60000")

    def test_testnet_accounts(self):
        status, data = self.get("/api/testnet/accounts")

        self.assertEqual(status, 200)
        self.assertEqual(
            [item["type"] for item in data["accounts"]], ["UNIFIED", "FUND"]
        )
        self.assertEqual(data["accounts"][0]["coins"][0]["coin"], "USDT")
        self.assertEqual(data["accounts"][1]["coins"][0]["kind"], "fiat")

    def test_order_preview_confirm_and_replay_guard(self):
        self.write_signal_report()
        status, data = self.post("/api/testnet/orders")

        self.assertEqual(status, 200)
        self.assertEqual(len(data["orders"]), 1)
        order = data["orders"][0]["order"]
        self.assertEqual(order["price"], "60.62")
        self.assertEqual(self.client.orders, [])

        status, _ = self.post("/api/testnet/execute", {
            "orderLinkId": order["orderLinkId"],
            "confirmation": "no",
        })
        self.assertEqual(status, 400)
        self.assertEqual(self.client.orders, [])

        status, result = self.post("/api/testnet/execute", {
            "orderLinkId": order["orderLinkId"],
            "confirmation": "CONFIRM",
        })
        self.assertEqual(status, 200)
        self.assertEqual(result["status"], "submitted")
        self.assertEqual(len(self.client.orders), 1)

        status, _ = self.post("/api/testnet/execute", {
            "orderLinkId": order["orderLinkId"],
            "confirmation": "CONFIRM",
        })
        self.assertEqual(status, 409)
        self.assertEqual(len(self.client.orders), 1)

    def test_testnet_execution_can_be_disabled(self):
        self.write_signal_report()
        config = json.loads(self.config_path.read_text(encoding="utf-8"))
        config["testnet_execution"] = False
        self.config_path.write_text(json.dumps(config), encoding="utf-8")

        self.assertEqual(self.post("/api/testnet/orders")[0], 409)
        self.assertEqual(self.client.orders, [])

    def test_no_mainnet_execution_route(self):
        self.assertEqual(self.post("/api/mainnet/execute", {
            "confirmation": "CONFIRM",
        })[0], 404)


if __name__ == "__main__":
    unittest.main()
