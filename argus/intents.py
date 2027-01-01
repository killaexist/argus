"""Заявки-намерения (order_intents) с уникальным intent_id."""

import hashlib
import json

from decimal import Decimal

from .domain import MARKET_CATEGORIES
from .risk import AccountState, RiskDecision, RiskLimits, TradeIdea, evaluate


def signal_intent_id(signal: dict) -> str:
    fields = {
        "symbol": signal.get("symbol"),
        "category": signal.get("category"),
        "side": signal.get("side"),
        "entry": str(signal.get("entry", "")),
        "stop": str(signal.get("stop", "")),
        "target": str(signal.get("target", "")),
        "quantity": str(signal.get("risk", {}).get("quantity", "0")),
        "horizon_minutes": int(signal.get("horizon_minutes", 240)),
        "confidence": signal.get("confidence", ""),
    }
    raw = json.dumps(
        fields, sort_keys=True, ensure_ascii=False, default=str
    )
    return "intent-" + hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


def _intent_record(signal: dict, mode: str, now_ms: int, intent_id: str):
    category = str(signal.get("category", ""))
    horizon = int(signal.get("horizon_minutes", 240))
    return {
        "intent_id": intent_id,
        "created_at_ms": int(now_ms),
        "updated_at_ms": int(now_ms),
        "mode": mode,
        "symbol": str(signal.get("symbol", "")),
        "category": category if category in MARKET_CATEGORIES else "spot",
        "side": str(signal.get("side", "")),
        "entry": str(signal.get("entry", "0")),
        "stop": str(signal.get("stop", "0")),
        "target": str(signal.get("target", "0")),
        "quantity": str(
            signal.get("risk", {}).get("quantity", "0")
        ),
        "horizon_minutes": horizon,
        "confidence": str(signal.get("confidence", "low")),
        "status": "pending",
        "position_id": None,
        "order_link_id": "",
        "error": "",
    }


def register_order_intent(
    storage,
    signal: dict,
    mode: str,
    now_ms: int,
    intent_id: str | None = None,
) -> tuple[dict, bool]:
    identifier = (
        intent_id
        or signal.get("intent_id")
        or signal_intent_id(signal)
    )
    existing = storage.load_order_intent(identifier)

    if existing is not None:
        return existing, False

    record = _intent_record(signal, mode, now_ms, identifier)
    storage.save_order_intent(record)
    stored = storage.load_order_intent(identifier)
    return (stored or record), True


def recheck_signal_risk(
    signal: dict,
    account: AccountState,
    limits: RiskLimits,
) -> RiskDecision:
    idea = TradeIdea(
        symbol=str(signal.get("symbol", "")),
        category=str(signal.get("category", "")),
        side=str(signal.get("side", "")),
        entry=Decimal(str(signal.get("entry", "0"))),
        stop=Decimal(str(signal.get("stop", "0"))),
        target=Decimal(str(signal.get("target", "0"))),
        horizon_minutes=int(signal.get("horizon_minutes", 240)),
        funding_rate=Decimal(str(signal.get("funding_rate", "0"))),
        spread_rate=Decimal(str(signal.get("spread_rate", "0"))),
        data_age_ms=signal.get("data_age_ms"),
    )
    return evaluate(idea, account, limits)


def risk_to_dict(risk: RiskDecision) -> dict:
    return {
        "approved": risk.approved,
        "reasons": list(risk.reasons),
        "quantity": str(risk.quantity),
        "position_value": str(risk.position_value),
        "max_loss": str(risk.max_loss),
        "net_profit": str(risk.net_profit),
        "reward_risk": str(round(risk.reward_risk, 4)),
        "safe_action": risk.safe_action,
    }
