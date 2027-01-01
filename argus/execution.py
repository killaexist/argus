"""Исполнение сигналов на Bybit testnet с ручным подтверждением."""

import hashlib
import json
import time

from decimal import ROUND_DOWN, Decimal

from .bybit_auth import BybitTestnetClient
from .intents import (
    recheck_signal_risk,
    register_order_intent,
    risk_to_dict,
    signal_intent_id,
)
from .kill_switch import entry_block_reason
from .policy import FROZEN_MESSAGE, is_tradable, require_tradable
from .risk import AccountState, RiskLimits


def quantize_step(value: Decimal, step: Decimal) -> Decimal:
    if step <= 0:
        raise ValueError("Шаг должен быть положительным")

    units = (value / step).to_integral_value(rounding=ROUND_DOWN)
    return (units * step).normalize()


def _decimal_text(value: Decimal) -> str:
    return format(value, "f")


def order_link_id(signal: dict) -> str:
    fields = {
        key: signal.get(key)
        for key in (
            "symbol", "category", "side", "entry", "stop",
            "target", "horizon_minutes", "confidence",
        )
    }
    fields["quantity"] = signal.get("risk", {}).get("quantity")
    raw = json.dumps(
        fields,
        sort_keys=True,
        ensure_ascii=False,
        default=str,
    )
    return "argus-" + hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


def build_order(signal: dict, instrument: dict) -> dict:
    if not signal.get("executable"):
        raise ValueError("Сигнал не прошёл проверку риска")

    require_tradable(
        signal.get("symbol"),
        signal.get("category"),
        signal.get("side"),
    )

    price_filter = instrument.get("priceFilter", {})
    lot_filter = instrument.get("lotSizeFilter", {})
    tick = Decimal(str(price_filter.get("tickSize", "0")))
    step = Decimal(str(lot_filter.get("qtyStep", "0")))

    if tick <= 0 or step <= 0:
        raise ValueError("Нет корректных tickSize/qtyStep инструмента")

    price = quantize_step(Decimal(str(signal["entry"])), tick)
    quantity = quantize_step(
        Decimal(str(signal["risk"]["quantity"])), step
    )
    min_quantity = Decimal(str(lot_filter.get("minOrderQty", "0")))
    min_notional = Decimal(str(
        lot_filter.get("minNotionalValue")
        or lot_filter.get("minNotional")
        or "0"
    ))

    if price <= 0 or quantity <= 0:
        raise ValueError("Ордер после округления имеет нулевой размер")

    if quantity < min_quantity:
        raise ValueError("Количество меньше minOrderQty")

    if price * quantity < min_notional:
        raise ValueError("Стоимость меньше минимального номинала")

    return {
        "category": signal["category"],
        "symbol": signal["symbol"],
        "side": "Buy" if signal["side"] == "buy" else "Sell",
        "orderType": "Limit",
        "qty": _decimal_text(quantity),
        "price": _decimal_text(price),
        "timeInForce": "GTC",
        "orderLinkId": order_link_id(signal),
    }


def testnet_status(client: BybitTestnetClient | None = None) -> dict:
    if client is None:
        client = BybitTestnetClient.from_env_file()

    info = client.api_info()
    wallet = client.wallet_balance()
    balances = []

    for account in wallet.get("list", []):
        for coin in account.get("coin", []):
            balance = Decimal(str(coin.get("walletBalance", "0")))

            if balance <= 0:
                continue

            balances.append({
                "coin": coin.get("coin"),
                "walletBalance": str(balance),
                "availableBalance": coin.get("availableBalance"),
            })

    return {
        "api_ok": True,
        "read_only": info.get("readOnly"),
        "balances": balances,
    }


def execute_signals(
    signals: list[dict],
    config: dict,
    confirm=input,
    client: BybitTestnetClient | None = None,
    storage=None,
) -> list[dict]:

    if config.get("testnet_execution") is not True:
        raise RuntimeError(
            "testnet_execution отключён в config/core.json"
        )

    if client is None:
        client = BybitTestnetClient.from_env_file()

    results = []

    for signal in signals:
        if not signal.get("executable"):
            continue

        base = {
            "symbol": signal.get("symbol"),
            "category": signal.get("category"),
            "side": signal.get("side"),
        }
        intent_id = signal_intent_id(signal)
        base["intent_id"] = intent_id

        if storage is not None:
            blocked = entry_block_reason(storage)

            if blocked:
                base["status"] = "rejected"
                base["error"] = blocked
                results.append(base)
                continue

            existing = storage.load_order_intent(intent_id)

            if existing is not None and existing["status"] in (
                "submitted", "filled", "closed",
            ):
                base["status"] = "duplicate"
                base["error"] = "Повтор intent_id"
                results.append(base)
                continue

        if not is_tradable(
            base["symbol"], base["category"], base["side"]
        ):
            base["status"] = "rejected"
            base["error"] = FROZEN_MESSAGE
            results.append(base)
            continue

        try:
            checked = recheck_signal_risk(
                signal,
                AccountState(Decimal(
                    str(config.get("paper_equity", 1000))
                )),
                RiskLimits.from_config(config.get("risk", {})),
            )
        except Exception as error:
            base["status"] = "rejected"
            base["error"] = f"Ошибка риск-движка: {error}"
            results.append(base)
            continue

        if not checked.approved:
            base["status"] = "rejected"
            base["error"] = "; ".join(checked.reasons)
            results.append(base)
            continue

        try:
            instrument = client.instrument(
                signal["symbol"], signal["category"]
            )
            order = build_order(signal, instrument)
            base["order"] = order
            prompt = (
                f"TESTNET {order['category']} {order['symbol']} "
                f"{order['side']} qty={order['qty']} "
                f"price={order['price']}; "
                f"стоп={signal['stop']}, цель={signal['target']}, "
                f"риск={signal.get('risk', {}).get('max_loss', '?')}. "
                "Введите CONFIRM для отправки: "
            )

            try:
                answer = confirm(prompt)
            except (EOFError, KeyboardInterrupt):
                answer = ""

            if answer != "CONFIRM":
                base["status"] = "skipped"
                results.append(base)
                continue

            now_ms = int(time.time() * 1000)

            if storage is not None:
                intent, created = register_order_intent(
                    storage, signal, "testnet", now_ms,
                    intent_id=intent_id,
                )

                if not created:
                    base["status"] = "duplicate"
                    base["error"] = "Повтор intent_id"
                    results.append(base)
                    continue

                storage.save_risk_check(
                    intent_id, now_ms, risk_to_dict(checked),
                    stage="preexecute",
                )

            if order["category"] == "linear":
                client.set_leverage(order["symbol"], 1)

            response = client.create_order(order)
            base["status"] = "submitted"
            base["orderId"] = response.get("orderId")
            base["orderLinkId"] = response.get(
                "orderLinkId", order["orderLinkId"]
            )
            base["response"] = response

            if storage is not None:
                storage.update_order_intent(
                    intent_id,
                    updated_at_ms=now_ms,
                    status="submitted",
                    order_link_id=order["orderLinkId"],
                )
                storage.save_execution({
                    "execution_id": f"testnet:{intent_id}",
                    "intent_id": intent_id,
                    "executed_at_ms": now_ms,
                    "price": order["price"],
                    "quantity": order["qty"],
                    "fee": "0",
                    "status": "submitted",
                    "details": {
                        "orderId": response.get("orderId"),
                        "orderLinkId": order["orderLinkId"],
                    },
                })

        except Exception as error:
            base["status"] = "error"
            base["error"] = str(error)

            if storage is not None:
                if storage.load_order_intent(intent_id) is None:
                    register_order_intent(
                        storage, signal, "testnet",
                        int(time.time() * 1000), intent_id=intent_id,
                    )
                storage.update_order_intent(
                    intent_id,
                    updated_at_ms=int(time.time() * 1000),
                    status="error",
                    error=str(error),
                )

        results.append(base)

    return results
