"""Счета Bybit Testnet: Единый торговый и Финансирования."""

from decimal import Decimal, InvalidOperation
from typing import Any


ACCOUNT_NAMES = {
    "UNIFIED": "Единый торговый счёт",
    "FUND": "Счёт финансирования",
}


def _decimal(value) -> Decimal:
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return Decimal(0)

    return number if number.is_finite() else Decimal(0)


def _text(value: Decimal) -> str:
    return format(value.normalize(), "f") if value else "0"


def _chunks(items: list[str], size: int = 10):
    for index in range(0, len(items), size):
        yield items[index:index + size]


def convert_catalog(client, account_type: str) -> dict:
    sources = client.convert_coins(account_type, 0).get("coins", [])
    targets = client.convert_coins(account_type, 1).get("coins", [])

    return {
        "from": {
            item["coin"]: item
            for item in sources
            if item.get("coin") and not item.get("disableFrom")
        },
        "to": {
            item["coin"]: item
            for item in targets
            if item.get("coin") and not item.get("disableTo")
        },
    }


def _fiat_codes(catalogs: dict) -> set[str]:
    codes = set()

    for catalog in catalogs.values():
        for group in ("from", "to"):
            for coin, item in catalog.get(group, {}).items():
                if item.get("coinType") == "fiat":
                    codes.add(coin)

    return codes


def _unified(client, values: dict) -> dict:
    wallet = client.wallet_balance()
    accounts = wallet.get("list") or [{}]
    account = accounts[0]
    coins = []

    for item in account.get("coin", []):
        balance = _decimal(item.get("walletBalance"))
        equity = _decimal(item.get("equity"))

        if not balance and not equity:
            continue

        coins.append({
            "coin": item.get("coin"),
            "walletBalance": _text(balance),
            "equity": _text(equity),
            "transferBalance": None,
            "locked": _text(_decimal(item.get("locked"))),
            "usdValue": _text(_decimal(item.get("usdValue"))),
        })

    names = [item["coin"] for item in coins if item["coin"]]
    transferable = {}

    for part in _chunks(names):
        result = client.coins_balance("UNIFIED", part)

        for item in result.get("balance", []):
            transferable[item.get("coin")] = _text(
                _decimal(item.get("transferBalance"))
            )

    for item in coins:
        item["transferBalance"] = transferable.get(item["coin"])

    return {
        "totalUsd": _text(_decimal(account.get("totalEquity"))),
        "totalWalletUsd": _text(_decimal(account.get("totalWalletBalance"))),
        "availableUsd": _text(_decimal(account.get("totalAvailableBalance"))),
        "coins": coins,
    }


def _fund(client, values: dict) -> dict:
    result = client.coins_balance("FUND")
    coins = []
    total = Decimal(0)
    known = True

    for item in result.get("balance", []):
        balance = _decimal(item.get("walletBalance"))

        if not balance:
            continue

        coin = item.get("coin")
        value = values.get(coin)

        if value is None:
            known = False
        else:
            total += value

        coins.append({
            "coin": coin,
            "walletBalance": _text(balance),
            "equity": None,
            "transferBalance": _text(_decimal(item.get("transferBalance"))),
            "locked": None,
            "usdValue": None if value is None else _text(value),
        })

    return {
        "totalUsd": _text(total) if known else None,
        "totalWalletUsd": None,
        "availableUsd": None,
        "coins": coins,
    }


def parse_amount(value) -> Decimal:
    if not isinstance(value, str) or len(value) > 40:
        raise ValueError("Сумма должна быть строкой")

    try:
        amount = Decimal(value.strip())
    except InvalidOperation as error:
        raise ValueError("Некорректная сумма") from error

    if not amount.is_finite() or amount <= 0:
        raise ValueError("Сумма должна быть положительной")

    return amount


def _check_accounts(*accounts) -> None:
    if any(account not in ACCOUNT_NAMES for account in accounts):
        raise ValueError("Допускаются только счета UNIFIED и FUND")

    if len(set(accounts)) != len(accounts):
        raise ValueError("Счета перевода должны различаться")


def transferable(client, account_type: str, coin: str) -> Decimal:
    result = client.coins_balance(account_type, [coin])

    for item in result.get("balance", []):
        if item.get("coin") == coin:
            return _decimal(item.get("transferBalance"))

    return Decimal(0)


def transfer(
    client,
    from_account: str,
    to_account: str,
    coin: str,
    amount: str,
) -> dict:
    _check_accounts(from_account, to_account)
    value = parse_amount(amount)
    available = transferable(client, from_account, coin)

    if value > available:
        raise ValueError(
            f"Недостаточно {coin} для перевода: доступно {_text(available)}"
        )

    response = client.inter_transfer(
        coin, _text(value), from_account, to_account
    )

    return {
        "transferId": response.get("transferId"),
        "status": response.get("status"),
        "coin": coin,
        "amount": _text(value),
        "fromAccount": from_account,
        "toAccount": to_account,
    }


def convert_options(client, account_type: str) -> dict:
    _check_accounts(account_type)
    catalog = convert_catalog(client, account_type)

    def item(data: dict, with_balance: bool) -> dict:
        result = {
            "coin": data["coin"],
            "kind": data.get("coinType") or "crypto",
        }

        if with_balance:
            result.update({
                "balance": _text(_decimal(data.get("balance"))),
                "min": data.get("singleFromMinLimit"),
                "max": data.get("singleFromMaxLimit"),
            })

        return result

    return {
        "account": account_type,
        "from": [
            item(data, True)
            for data in catalog["from"].values()
            if _decimal(data.get("balance")) > 0
        ],
        "to": [item(data, False) for data in catalog["to"].values()],
    }


def request_quote(
    client,
    account_type: str,
    from_coin: str,
    to_coin: str,
    amount: str,
) -> dict:
    _check_accounts(account_type)
    value = parse_amount(amount)

    if from_coin == to_coin:
        raise ValueError("Монеты конвертации должны различаться")

    catalog = convert_catalog(client, account_type)
    source = catalog["from"].get(from_coin)
    target = catalog["to"].get(to_coin)

    if source is None:
        raise ValueError(f"{from_coin} нельзя продать с этого счёта")

    if target is None:
        raise ValueError(f"Конвертация в {to_coin} недоступна")

    balance = _decimal(source.get("balance"))

    if value > balance:
        raise ValueError(
            f"Недостаточно {from_coin}: доступно {_text(balance)}"
        )

    minimum = _decimal(source.get("singleFromMinLimit"))
    maximum = _decimal(source.get("singleFromMaxLimit"))

    if minimum and value < minimum:
        raise ValueError(f"Минимальная сумма {from_coin}: {_text(minimum)}")

    if maximum and value > maximum:
        raise ValueError(f"Максимальная сумма {from_coin}: {_text(maximum)}")

    quote = client.convert_quote(
        account_type,
        from_coin,
        to_coin,
        _text(value),
        source.get("coinType") or "crypto",
        target.get("coinType") or "crypto",
    )

    return {
        "quoteTxId": quote.get("quoteTxId"),
        "account": account_type,
        "fromCoin": quote.get("fromCoin", from_coin),
        "toCoin": quote.get("toCoin", to_coin),
        "fromAmount": quote.get("fromAmount", _text(value)),
        "toAmount": quote.get("toAmount"),
        "exchangeRate": quote.get("exchangeRate"),
        "expiredTime": int(quote.get("expiredTime") or 0),
    }


def account_overview(client) -> dict:
    catalogs = {}
    warnings = []

    for account_type in ACCOUNT_NAMES:
        try:
            catalogs[account_type] = convert_catalog(client, account_type)
        except Exception as error:
            warnings.append(f"Каталог конвертации {account_type}: {error}")

    fiat = _fiat_codes(catalogs)
    fund_values = {
        coin: _decimal(item.get("uBalance"))
        for coin, item in catalogs.get("FUND", {}).get("from", {}).items()
        if item.get("uBalance") not in (None, "")
    }
    accounts = []

    for account_type, loader, values in (
        ("UNIFIED", _unified, {}),
        ("FUND", _fund, fund_values),
    ):
        account: dict[str, Any] = {
            "type": account_type,
            "name": ACCOUNT_NAMES[account_type],
        }

        try:
            account.update(loader(client, values))
        except Exception as error:
            account.update({"coins": [], "error": str(error)})

        for item in account["coins"]:
            item["kind"] = "fiat" if item["coin"] in fiat else "crypto"

        accounts.append(account)

    return {"accounts": accounts, "warnings": warnings}
