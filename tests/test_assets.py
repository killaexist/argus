"""Тесты обзора счетов Bybit Testnet без сетевых вызовов."""

import unittest

from argus.assets import account_overview
from argus.bybit_auth import BybitTestnetClient


class FakeAssetClient:

    def __init__(self, fail_fund=False):
        self.fail_fund = fail_fund
        self.unified_requests = []

    def wallet_balance(self):
        return {"list": [{
            "totalEquity": "100500",
            "totalWalletBalance": "90500",
            "totalAvailableBalance": "90000",
            "coin": [
                {"coin": "BTC", "walletBalance": "2", "equity": "2",
                 "locked": "0", "usdValue": "99500"},
                {"coin": "USDT", "walletBalance": "1000", "equity": "1000",
                 "locked": "20", "usdValue": "1000"},
                {"coin": "ETH", "walletBalance": "0", "equity": "0"},
            ],
        }]}

    def coins_balance(self, account_type, coins=None):
        if account_type == "UNIFIED":
            self.unified_requests.append(list(coins))
            return {"balance": [
                {"coin": coin, "transferBalance": "980" if coin == "USDT" else "2"}
                for coin in coins
            ]}

        if self.fail_fund:
            raise RuntimeError("fund unavailable")

        return {"balance": [
            {"coin": "USDT", "walletBalance": "18000", "transferBalance": "18000"},
            {"coin": "EUR", "walletBalance": "50", "transferBalance": "40"},
            {"coin": "BTC", "walletBalance": "0", "transferBalance": "0"},
        ]}

    def convert_coins(self, account_type, side):
        if side == 0:
            return {"coins": [
                {"coin": "USDT", "coinType": "crypto", "uBalance": "18000"},
                {"coin": "EUR", "coinType": "fiat", "uBalance": "54.1"},
            ]}

        return {"coins": [
            {"coin": "BTC", "coinType": "crypto"},
            {"coin": "EUR", "coinType": "fiat"},
        ]}


class TestAccountOverview(unittest.TestCase):

    def test_both_accounts_and_fiat(self):
        client = FakeAssetClient()
        data = account_overview(client)
        unified, fund = data["accounts"]

        self.assertEqual(unified["type"], "UNIFIED")
        self.assertEqual(unified["totalUsd"], "100500")
        self.assertEqual([item["coin"] for item in unified["coins"]], ["BTC", "USDT"])
        self.assertEqual(unified["coins"][1]["transferBalance"], "980")
        self.assertEqual(unified["coins"][1]["locked"], "20")
        self.assertEqual(client.unified_requests, [["BTC", "USDT"]])

        self.assertEqual(fund["type"], "FUND")
        self.assertEqual([item["coin"] for item in fund["coins"]], ["USDT", "EUR"])
        self.assertEqual(fund["coins"][1]["kind"], "fiat")
        self.assertEqual(fund["coins"][0]["kind"], "crypto")
        self.assertEqual(fund["totalUsd"], "18054.1")
        self.assertEqual(data["warnings"], [])

    def test_failed_account_does_not_hide_other(self):
        data = account_overview(FakeAssetClient(fail_fund=True))
        unified, fund = data["accounts"]

        self.assertEqual(len(unified["coins"]), 2)
        self.assertEqual(fund["coins"], [])
        self.assertIn("fund unavailable", fund["error"])


class TestAssetClientValidation(unittest.TestCase):

    def setUp(self):
        self.client = BybitTestnetClient("key", "secret")

    def test_rejects_unknown_account(self):
        with self.assertRaises(ValueError):
            self.client.coins_balance("SPOT", ["USDT"])

    def test_unified_requires_coin_list(self):
        with self.assertRaises(ValueError):
            self.client.coins_balance("UNIFIED")

    def test_rejects_invalid_coin_and_large_batch(self):
        with self.assertRaises(ValueError):
            self.client.coins_balance("FUND", ["usdt"])

        with self.assertRaises(ValueError):
            self.client.coins_balance("FUND", [f"C{i}" for i in range(11)])


if __name__ == "__main__":
    unittest.main()
