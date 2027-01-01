"""Тесты веб-интерфейса без сетевых вызовов."""

import json
import os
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
    "horizon_minutes": 240,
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
        self.transfers = []
        self.executed = []
        self.quote_ttl_ms = 15_000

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
        if side == 0:
            return {"coins": [
                {"coin": "EUR", "coinType": "fiat", "balance": "25"},
                {"coin": "USDT", "coinType": "crypto", "balance": "100",
                 "singleFromMinLimit": "1", "singleFromMaxLimit": "1000"},
            ]}

        return {"coins": [
            {"coin": "EUR", "coinType": "fiat"},
            {"coin": "BTC", "coinType": "crypto"},
        ]}

    def inter_transfer(self, coin, amount, from_account, to_account):
        self.transfers.append((coin, amount, from_account, to_account))
        return {"transferId": "t-1", "status": "SUCCESS"}

    def convert_quote(self, account_type, from_coin, to_coin, amount,
                      from_type, to_type):
        return {
            "quoteTxId": f"q{len(self.executed) + 1}",
            "fromCoin": from_coin, "toCoin": to_coin,
            "fromAmount": amount, "toAmount": "0.0002",
            "exchangeRate": "0.00002",
            "expiredTime": str(int(time.time() * 1000) + self.quote_ttl_ms),
        }

    def convert_execute(self, quote_tx_id):
        self.executed.append(quote_tx_id)
        return {"quoteTxId": quote_tx_id, "exchangeStatus": "processing"}

    def convert_result(self, quote_tx_id, account_type):
        return {"result": {"exchangeStatus": "success", "fromCoin": "USDT"}}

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
        config["testnet_asset_management"] = True
        config["database"] = str(root / "web.sqlite3")
        config.setdefault("maintenance", {}).update({
            "backup_directory": str(root / "backups"),
            "archive_directory": str(root / "archive"),
            "log_file": str(root / "logs" / "argus.jsonl"),
        })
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

    def test_quality_and_health_endpoints(self):
        status, quality = self.get("/api/quality")
        self.assertEqual(status, 200)
        self.assertIn("gaps", quality)
        self.assertIn("outliers", quality)
        self.assertIn("stale", quality)
        self.assertIn("collectors", quality)
        self.assertIn("candles", quality["collectors"])
        self.assertIn("streams", quality["collectors"])
        self.assertIn("news", quality["collectors"])
        self.assertIn("macro", quality["collectors"])
        self.assertIn("sources", quality)

        status, health = self.get("/api/health")
        self.assertEqual(status, 200)
        self.assertIn(health["status"], ("ok", "degraded", "error"))
        self.assertTrue(health["database"]["ok"])
        self.assertIn("disk", health)
        self.assertIn("backups", health)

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

        status, data = self.post("/api/analysis", origin="https://evil.example")
        self.assertEqual(status, 403)
        self.assertEqual(data["reason"], "origin")

        port = self.server.server_address[1]
        status, data = self.request("POST", "/api/analysis", {}, {
            "Content-Type": "application/json",
            "Origin": f"http://localhost:{port}",
            "X-CSRF-Token": "stale-token",
        })
        self.assertEqual(status, 403)
        self.assertEqual(data["reason"], "csrf")
        self.assertIn("Обновите страницу", data["error"])

    def test_public_origin_only_when_configured(self):
        server = create_server(
            self.temp.name, 0, config_path=str(self.config_path),
            public_origin="https://argus.example",
        )
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        original, self.server = self.server, server

        try:
            self.assertEqual(self.post(
                "/api/unknown", origin="https://argus.example"
            )[0], 404)
            self.assertEqual(self.post(
                "/api/unknown", origin="https://evil.example"
            )[0], 403)
        finally:
            self.server = original
            server.shutdown()
            server.server_close()
            thread.join()

        self.assertEqual(self.post(
            "/api/unknown", origin="https://argus.example"
        )[0], 403)

    def test_localhost_origin_accepted(self):
        port = self.server.server_address[1]
        status, _ = self.post(
            "/api/testnet/transfer",
            {"fromAccount": "FUND", "toAccount": "UNIFIED", "coin": "EUR",
             "amount": "0", "confirmation": "CONFIRM"},
            origin=f"http://localhost:{port}",
        )
        self.assertEqual(status, 400)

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

        with mock.patch.dict(os.environ, {"BYBIT_TESTNET_API_KEY": "secret"}), \
                mock.patch("argus.web.subprocess.run", return_value=completed) as run:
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
        self.assertNotIn("BYBIT_TESTNET_API_KEY", run.call_args.kwargs["env"])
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

    def set_config(self, key, value):
        config = json.loads(self.config_path.read_text(encoding="utf-8"))
        config[key] = value
        self.config_path.write_text(json.dumps(config), encoding="utf-8")

    def test_transfer_requires_confirm_and_flag(self):
        body = {
            "fromAccount": "FUND", "toAccount": "UNIFIED",
            "coin": "EUR", "amount": "10",
        }

        self.assertEqual(self.post("/api/testnet/transfer", body)[0], 400)
        self.assertEqual(self.post("/api/testnet/transfer", {
            **body, "confirmation": "CONFIRM",
        }, secure=False)[0], 403)

        status, result = self.post("/api/testnet/transfer", {
            **body, "confirmation": "CONFIRM",
        })
        self.assertEqual(status, 200)
        self.assertEqual(result["status"], "SUCCESS")
        self.assertEqual(self.client.transfers, [("EUR", "10", "FUND", "UNIFIED")])

        self.assertEqual(self.post("/api/testnet/transfer", {
            **body, "amount": "26", "confirmation": "CONFIRM",
        })[0], 400)

        self.set_config("testnet_asset_management", False)
        self.assertEqual(self.post("/api/testnet/transfer", {
            **body, "confirmation": "CONFIRM",
        })[0], 409)
        self.assertEqual(len(self.client.transfers), 1)

    def test_convert_options_and_flow(self):
        status, options = self.get("/api/testnet/convert/options?account=FUND")
        self.assertEqual(status, 200)
        self.assertEqual({item["kind"] for item in options["to"]}, {"fiat", "crypto"})
        self.assertEqual(self.get("/api/testnet/convert/options?account=X")[0], 400)

        status, quote = self.post("/api/testnet/convert/quote", {
            "account": "FUND", "fromCoin": "USDT",
            "toCoin": "BTC", "amount": "10",
        })
        self.assertEqual(status, 200)
        quote_id = quote["quoteTxId"]

        self.assertEqual(self.post("/api/testnet/convert/confirm", {
            "quoteTxId": quote_id, "confirmation": "yes",
        })[0], 400)
        self.assertEqual(self.client.executed, [])

        status, result = self.post("/api/testnet/convert/confirm", {
            "quoteTxId": quote_id, "confirmation": "CONFIRM",
        })
        self.assertEqual(status, 200)
        self.assertEqual(result["exchangeStatus"], "processing")

        self.assertEqual(self.post("/api/testnet/convert/confirm", {
            "quoteTxId": quote_id, "confirmation": "CONFIRM",
        })[0], 409)
        self.assertEqual(self.client.executed, [quote_id])

        status, data = self.get(
            f"/api/testnet/convert/status?quoteTxId={quote_id}"
        )
        self.assertEqual(status, 200)
        self.assertEqual(data["exchangeStatus"], "success")

    def test_expired_and_unknown_quotes_rejected(self):
        self.client.quote_ttl_ms = -1
        _, quote = self.post("/api/testnet/convert/quote", {
            "account": "FUND", "fromCoin": "USDT",
            "toCoin": "BTC", "amount": "10",
        })

        self.assertEqual(self.post("/api/testnet/convert/confirm", {
            "quoteTxId": quote["quoteTxId"], "confirmation": "CONFIRM",
        })[0], 409)
        self.assertEqual(self.post("/api/testnet/convert/confirm", {
            "quoteTxId": "unknown", "confirmation": "CONFIRM",
        })[0], 400)
        self.assertEqual(self.client.executed, [])

    def test_no_mainnet_execution_route(self):
        self.assertEqual(self.post("/api/mainnet/execute", {
            "confirmation": "CONFIRM",
        })[0], 404)


if __name__ == "__main__":
    unittest.main()
