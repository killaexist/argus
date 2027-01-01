"""Тесты обзора счетов Bybit Testnet без сетевых вызовов."""

import unittest

from unittest import mock

from argus.assets import (
    account_overview,
    convert_options,
    request_quote,
    transfer,
)
from argus.bybit_auth import BybitTestnetClient


class FakeAssetClient:

    def __init__(self, fail_fund=False):
        self.fail_fund = fail_fund
        self.unified_requests = []
        self.transfers = []
        self.quotes = []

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
                {"coin": "USDT", "coinType": "crypto", "uBalance": "18000",
                 "balance": "18000", "singleFromMinLimit": "1",
                 "singleFromMaxLimit": "5000"},
                {"coin": "EUR", "coinType": "fiat", "uBalance": "54.1",
                 "balance": "50"},
                {"coin": "ETH", "coinType": "crypto", "balance": "0"},
            ]}

        return {"coins": [
            {"coin": "BTC", "coinType": "crypto"},
            {"coin": "EUR", "coinType": "fiat"},
            {"coin": "DOGE", "coinType": "crypto", "disableTo": True},
        ]}

    def inter_transfer(self, coin, amount, from_account, to_account):
        self.transfers.append((coin, amount, from_account, to_account))
        return {"transferId": "t-1", "status": "SUCCESS"}

    def convert_quote(self, account_type, from_coin, to_coin, amount,
                      from_type, to_type):
        self.quotes.append((account_type, from_coin, to_coin, amount,
                            from_type, to_type))
        return {
            "quoteTxId": "q-1", "fromCoin": from_coin, "toCoin": to_coin,
            "fromAmount": amount, "toAmount": "42", "exchangeRate": "0.9",
            "expiredTime": "1700000015000",
        }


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


class TestTransfers(unittest.TestCase):

    def setUp(self):
        self.client = FakeAssetClient()

    def test_transfer_within_available(self):
        result = transfer(self.client, "FUND", "UNIFIED", "USDT", "1500.50")

        self.assertEqual(result["status"], "SUCCESS")
        self.assertEqual(
            self.client.transfers, [("USDT", "1500.5", "FUND", "UNIFIED")]
        )

    def test_transfer_rejects_excess_and_bad_input(self):
        cases = [
            ("FUND", "UNIFIED", "USDT", "18000.01"),
            ("FUND", "FUND", "USDT", "1"),
            ("FUND", "SPOT", "USDT", "1"),
            ("FUND", "UNIFIED", "USDT", "-1"),
            ("FUND", "UNIFIED", "USDT", "NaN"),
            ("FUND", "UNIFIED", "USDT", 5),
        ]

        for case in cases:
            with self.subTest(case=case):
                with self.assertRaises(ValueError):
                    transfer(self.client, *case)

        self.assertEqual(self.client.transfers, [])


class TestConvert(unittest.TestCase):

    def setUp(self):
        self.client = FakeAssetClient()

    def test_options_group_balances_and_targets(self):
        data = convert_options(self.client, "FUND")

        self.assertEqual([item["coin"] for item in data["from"]], ["USDT", "EUR"])
        self.assertEqual(data["from"][1]["kind"], "fiat")
        self.assertEqual([item["coin"] for item in data["to"]], ["BTC", "EUR"])

    def test_quote_uses_coin_types(self):
        quote = request_quote(self.client, "FUND", "USDT", "EUR", "10")

        self.assertEqual(quote["quoteTxId"], "q-1")
        self.assertEqual(quote["expiredTime"], 1700000015000)
        self.assertEqual(
            self.client.quotes,
            [("FUND", "USDT", "EUR", "10", "crypto", "fiat")],
        )

    def test_quote_limits_and_availability(self):
        cases = [
            ("FUND", "USDT", "BTC", "0.5"),
            ("FUND", "USDT", "BTC", "5001"),
            ("FUND", "ETH", "BTC", "1"),
            ("FUND", "USDT", "DOGE", "10"),
            ("FUND", "USDT", "USDT", "10"),
            ("SPOT", "USDT", "BTC", "10"),
        ]

        for case in cases:
            with self.subTest(case=case):
                with self.assertRaises(ValueError):
                    request_quote(self.client, *case)

        self.assertEqual(self.client.quotes, [])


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

    def test_transfer_and_convert_guards(self):
        with self.assertRaises(ValueError):
            self.client.inter_transfer("USDT", "1", "FUND", "FUND")

        with self.assertRaises(ValueError):
            self.client.inter_transfer("USDT", "1", "FUND", "CONTRACT")

        with self.assertRaises(ValueError):
            self.client.convert_quote("FUND", "USDT", "USDT", "1")

        with self.assertRaises(ValueError):
            self.client.convert_execute("../bad")

    def test_inter_transfer_payload(self):
        with mock.patch.object(
            self.client, "_request", return_value={"status": "SUCCESS"}
        ) as call:
            self.client.inter_transfer("USDT", "5", "FUND", "UNIFIED")

        method, path = call.call_args.args
        body = call.call_args.kwargs["body"]
        self.assertEqual((method, path), (
            "POST", "/v5/asset/transfer/inter-transfer"
        ))
        self.assertEqual(body["fromAccountType"], "FUND")
        self.assertEqual(body["toAccountType"], "UNIFIED")
        self.assertEqual(len(body["transferId"]), 36)
        self.assertIn("api-testnet.bybit.com", self.client.BASE_URL)


if __name__ == "__main__":
    unittest.main()
