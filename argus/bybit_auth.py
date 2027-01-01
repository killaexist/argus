"""Подписанный клиент Bybit V5 исключительно для testnet."""

import hashlib
import hmac
import json
import os
import re
import time
import uuid

from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


TESTNET_BASE_URL = "https://api-testnet.bybit.com"
ALLOWED_CATEGORIES = ("spot", "linear")
ASSET_ACCOUNTS = {
    "UNIFIED": "eb_convert_uta",
    "FUND": "eb_convert_funding",
}


def load_env(path: str = ".env", export: bool = True) -> dict:
    file = Path(path)
    loaded: dict[str, str] = {}

    if not file.exists():
        return loaded

    for raw_line in file.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()

        if not line or line.startswith("#"):
            continue

        if line.startswith("export "):
            line = line[7:].strip()

        if "=" not in line:
            continue

        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip("\"").strip("'")

        if not key:
            continue

        if export:
            os.environ.setdefault(key, value)

        loaded[key] = value

    return loaded


def resolve_credentials(values) -> tuple[str, str]:
    key = values.get("BYBIT_TESTNET_API_KEY", "")
    secret = values.get("BYBIT_TESTNET_API_SECRET", "")
    testnet_flag = values.get("BYBIT_TESTNET", "").lower() in (
        "1", "true", "yes", "on"
    )

    if (not key or not secret) and testnet_flag:
        key = key or values.get("BYBIT_API_KEY", "")
        secret = secret or values.get("BYBIT_API_SECRET", "")

    return key, secret


class BybitTestnetClient:

    BASE_URL = TESTNET_BASE_URL

    def __init__(
        self,
        api_key: str | None = None,
        api_secret: str | None = None,
        recv_window: int = 5000,
        timeout: int = 12,
    ):
        if not api_key or not api_secret:
            key, secret = resolve_credentials(os.environ)
            api_key = api_key or key
            api_secret = api_secret or secret

        self.api_key = api_key or ""
        self.api_secret = api_secret or ""

        if not self.api_key or not self.api_secret:
            raise RuntimeError(
                "Нужны BYBIT_TESTNET_API_KEY/SECRET в .env "
                "или BYBIT_API_KEY/SECRET при BYBIT_TESTNET=true"
            )

        self.recv_window = int(recv_window)
        self.timeout = int(timeout)

    @staticmethod
    def _check_symbol(symbol: str) -> None:
        if not re.fullmatch(r"[A-Z0-9]{2,30}", symbol):
            raise ValueError("Некорректный символ")

    @staticmethod
    def _check_coin(coin: str) -> None:
        if not isinstance(coin, str) or not re.fullmatch(r"[A-Z0-9]{1,20}", coin):
            raise ValueError("Некорректная монета")

    @staticmethod
    def _check_account(account_type: str) -> None:
        if account_type not in ASSET_ACCOUNTS:
            raise ValueError("Допускаются только счета UNIFIED и FUND")

    @staticmethod
    def _check_category(category: str) -> None:
        if category not in ALLOWED_CATEGORIES:
            raise ValueError("Допускаются только spot и linear")

    @classmethod
    def from_env_file(cls, path: str = ".env", **options) -> "BybitTestnetClient":
        values = {**os.environ, **load_env(path, export=False)}
        key, secret = resolve_credentials(values)
        return cls(key or None, secret or None, **options)

    def signature(self, timestamp: str, payload: str) -> str:
        message = (
            timestamp
            + self.api_key
            + str(self.recv_window)
            + payload
        ).encode("utf-8")

        return hmac.new(
            self.api_secret.encode("utf-8"),
            message,
            hashlib.sha256,
        ).hexdigest()

    def _request(
        self,
        method: str,
        path: str,
        params: dict | None = None,
        body: dict | None = None,
    ) -> dict:
        method = method.upper()

        if method == "GET":
            payload = urlencode(params or {})
            url = f"{self.BASE_URL}{path}"

            if payload:
                url += f"?{payload}"

            data = None
        elif method == "POST":
            payload = json.dumps(
                body or {},
                separators=(",", ":"),
                ensure_ascii=False,
            )
            url = f"{self.BASE_URL}{path}"
            data = payload.encode("utf-8")
        else:
            raise ValueError("Неподдерживаемый HTTP-метод")

        timestamp = str(int(time.time() * 1000))
        headers = {
            "X-BAPI-API-KEY": self.api_key,
            "X-BAPI-SIGN": self.signature(timestamp, payload),
            "X-BAPI-TIMESTAMP": timestamp,
            "X-BAPI-RECV-WINDOW": str(self.recv_window),
            "Content-Type": "application/json",
            "User-Agent": "ARGUS-Core/0.7.0",
        }
        request = Request(url, data=data, headers=headers, method=method)

        try:
            with urlopen(request, timeout=self.timeout) as response:
                result = json.load(response)
        except HTTPError as error:
            try:
                detail = json.loads(error.read().decode("utf-8"))
                message = detail.get("retMsg", str(error))
            except (ValueError, UnicodeDecodeError):
                message = str(error)

            raise RuntimeError(
                f"Bybit testnet HTTP {error.code}: {message}"
            ) from error
        except (URLError, TimeoutError) as error:
            raise RuntimeError(f"Bybit testnet недоступен: {error}") from error

        if not isinstance(result, dict):
            raise RuntimeError("Некорректный ответ Bybit testnet")

        if result.get("retCode") != 0:
            raise RuntimeError(
                f"Bybit testnet {result.get('retCode')}: "
                f"{result.get('retMsg', 'unknown error')}"
            )

        return result.get("result", {})

    def api_info(self) -> dict:
        return self._request("GET", "/v5/user/query-api")

    def wallet_balance(self, account_type: str = "UNIFIED") -> dict:
        return self._request(
            "GET",
            "/v5/account/wallet-balance",
            {"accountType": account_type},
        )

    def coins_balance(
        self,
        account_type: str,
        coins: list[str] | None = None,
    ) -> dict:
        self._check_account(account_type)
        params = {"accountType": account_type}

        if coins:
            if len(coins) > 10:
                raise ValueError("Не больше 10 монет за запрос")

            for coin in coins:
                self._check_coin(coin)

            params["coin"] = ",".join(coins)
        elif account_type == "UNIFIED":
            raise ValueError("Для UNIFIED нужен список монет")

        return self._request(
            "GET",
            "/v5/asset/transfer/query-account-coins-balance",
            params,
        )

    def convert_coins(self, account_type: str, side: int) -> dict:
        self._check_account(account_type)

        if side not in (0, 1):
            raise ValueError("side должен быть 0 или 1")

        return self._request(
            "GET",
            "/v5/asset/exchange/query-coin-list",
            {"accountType": ASSET_ACCOUNTS[account_type], "side": side},
        )

    def inter_transfer(
        self,
        coin: str,
        amount: str,
        from_account: str,
        to_account: str,
    ) -> dict:
        self._check_coin(coin)
        self._check_account(from_account)
        self._check_account(to_account)

        if from_account == to_account:
            raise ValueError("Счета перевода должны различаться")

        return self._request("POST", "/v5/asset/transfer/inter-transfer", body={
            "transferId": str(uuid.uuid4()),
            "coin": coin,
            "amount": amount,
            "fromAccountType": from_account,
            "toAccountType": to_account,
        })

    def convert_quote(
        self,
        account_type: str,
        from_coin: str,
        to_coin: str,
        amount: str,
        from_type: str = "crypto",
        to_type: str = "crypto",
    ) -> dict:
        self._check_account(account_type)
        self._check_coin(from_coin)
        self._check_coin(to_coin)

        if from_coin == to_coin:
            raise ValueError("Монеты конвертации должны различаться")

        if {from_type, to_type} - {"crypto", "fiat"}:
            raise ValueError("Некорректный тип монеты")

        return self._request("POST", "/v5/asset/exchange/quote-apply", body={
            "accountType": ASSET_ACCOUNTS[account_type],
            "fromCoin": from_coin,
            "toCoin": to_coin,
            "requestCoin": from_coin,
            "requestAmount": amount,
            "fromCoinType": from_type,
            "toCoinType": to_type,
        })

    def convert_execute(self, quote_tx_id: str) -> dict:
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", quote_tx_id or ""):
            raise ValueError("Некорректный quoteTxId")

        return self._request("POST", "/v5/asset/exchange/convert-execute", body={
            "quoteTxId": quote_tx_id,
        })

    def convert_result(self, quote_tx_id: str, account_type: str) -> dict:
        self._check_account(account_type)

        if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", quote_tx_id or ""):
            raise ValueError("Некорректный quoteTxId")

        return self._request(
            "GET",
            "/v5/asset/exchange/convert-result-query",
            {
                "quoteTxId": quote_tx_id,
                "accountType": ASSET_ACCOUNTS[account_type],
            },
        )

    def instrument(self, symbol: str, category: str) -> dict:
        self._check_symbol(symbol)
        self._check_category(category)
        result = self._request(
            "GET",
            "/v5/market/instruments-info",
            {"category": category, "symbol": symbol},
        )
        items = result.get("list", [])

        if not items:
            raise RuntimeError(f"Инструмент не найден: {category} {symbol}")

        return items[0]

    def set_leverage(self, symbol: str, leverage: int = 1) -> dict:
        self._check_symbol(symbol)

        if leverage != 1:
            raise ValueError("На linear допускается только плечо 1x")

        return self._request("POST", "/v5/position/set-leverage", body={
            "category": "linear",
            "symbol": symbol,
            "buyLeverage": "1",
            "sellLeverage": "1",
        })

    def create_order(self, order: dict) -> dict:
        category = order.get("category", "")
        symbol = order.get("symbol", "")
        self._check_category(category)
        self._check_symbol(symbol)

        if category != "spot":
            raise ValueError("На testnet разрешены только спотовые ордера")

        if order.get("orderType") != "Limit":
            raise ValueError("Допускаются только лимитные ордера")

        if order.get("side") not in ("Buy", "Sell"):
            raise ValueError("Некорректное направление ордера")

        return self._request("POST", "/v5/order/create", body=order)
