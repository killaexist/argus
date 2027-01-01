"""Decision Engine: объяснимое решение BUY/NO_TRADE/... с учётом EV и риска."""

import hashlib
import json
import time

from dataclasses import dataclass, field, replace
from decimal import Decimal

from .performance import expected_value
from .risk import (
    AccountState,
    RiskDecision,
    RiskLimits,
    TradeIdea,
    evaluate,
)


ACTIONS = (
    "BUY", "SELL", "HOLD", "REDUCE", "EXIT", "WAIT", "NO_TRADE",
)
HORIZON_MINUTES = 240
CONFIDENCE_LEVELS = ("high", "medium", "low")


@dataclass(slots=True)
class DecisionRequest:
    symbol: str
    category: str
    p_win: Decimal | float
    avg_win: Decimal | float
    avg_loss: Decimal | float
    costs: Decimal | float
    uncertainty: Decimal | float = Decimal(0)
    cost_uncertainty: Decimal | float = Decimal(0)
    data_time_ms: int | None = None
    now_ms: int | None = None
    spread_rate: Decimal | float = Decimal(0)
    slippage_rate: Decimal | float | None = None
    horizon_minutes: int = HORIZON_MINUTES
    model_versions: dict[str, str] = field(default_factory=dict)
    sources: tuple[str, ...] = ()
    arguments_for: tuple[str, ...] = ()
    arguments_against: tuple[str, ...] = ()
    revision_conditions: tuple[str, ...] = ()
    has_position: bool = False
    position_side: str = "long"
    sell_requested: bool = False
    reduce_requested: bool = False
    exit_signal: bool = False
    idea: TradeIdea | None = None


@dataclass(frozen=True, slots=True)
class Decision:
    decision_id: str
    created_at_ms: int
    symbol: str
    category: str
    action: str
    confidence: str
    probability: Decimal
    expected_value: Decimal
    expected_value_lower: Decimal
    horizon_minutes: int
    data_time_ms: int | None
    data_age_ms: int | None
    arguments_for: tuple[str, ...]
    arguments_against: tuple[str, ...]
    sources: tuple[str, ...]
    model_versions: tuple[tuple[str, str], ...]
    revision_conditions: tuple[str, ...]
    reasons: tuple[str, ...]
    risk: RiskDecision | None = None

    @property
    def safe_action(self) -> str:
        if self.action in ("BUY", "SELL", "HOLD", "REDUCE", "EXIT"):
            return self.action
        return self.action

    def to_dict(self) -> dict:
        risk = None

        if self.risk is not None:
            risk = {
                "approved": self.risk.approved,
                "reasons": list(self.risk.reasons),
                "quantity": str(self.risk.quantity),
                "position_value": str(self.risk.position_value),
                "max_loss": str(self.risk.max_loss),
                "net_profit": str(self.risk.net_profit),
                "reward_risk": str(round(self.risk.reward_risk, 4)),
                "safe_action": self.risk.safe_action,
            }

        return {
            "decision_id": self.decision_id,
            "created_at_ms": self.created_at_ms,
            "symbol": self.symbol,
            "category": self.category,
            "action": self.action,
            "safe_action": self.safe_action,
            "confidence": self.confidence,
            "probability": str(self.probability),
            "expected_value": str(self.expected_value),
            "expected_value_lower": str(self.expected_value_lower),
            "horizon_minutes": self.horizon_minutes,
            "data_time_ms": self.data_time_ms,
            "data_age_ms": self.data_age_ms,
            "arguments_for": list(self.arguments_for),
            "arguments_against": list(self.arguments_against),
            "sources": list(self.sources),
            "model_versions": dict(self.model_versions),
            "revision_conditions": list(self.revision_conditions),
            "reasons": list(self.reasons),
            "risk": risk,
        }


def confidence_from_probability(
    probability: Decimal | float,
    uncertainty: Decimal | float = 0,
) -> str:
    value = Decimal(str(probability)) - Decimal(str(uncertainty))

    if value >= Decimal("0.65"):
        return "high"
    if value >= Decimal("0.55"):
        return "medium"
    return "low"


def _decimal(value: object, name: str) -> Decimal:
    number = Decimal(str(value))

    if not number.is_finite():
        raise ValueError(f"Некорректное значение: {name}")

    return number


def _revision_conditions(
    request: DecisionRequest,
    action: str,
) -> tuple[str, ...]:
    if request.revision_conditions:
        return tuple(request.revision_conditions)

    if action == "BUY":
        return (
            "EV упадёт ниже нуля или изменится режим рынка",
            "Данные станут старше 10 секунд",
            "Сработает стоп, цель или истекут 240 минут",
        )
    if action in ("WAIT", "NO_TRADE"):
        return (
            "Появятся свежие данные и положительная нижняя оценка EV",
            "Изменится режим рынка или условия риска",
        )
    return (
        "Сработает стоп, цель или истекут 240 минут",
        "Изменится оценка EV или режим рынка",
    )


def _finish(
    request: DecisionRequest,
    *,
    now_ms: int,
    action: str,
    probability: Decimal,
    ev: Decimal,
    ev_lower: Decimal,
    age: int | None,
    reasons: tuple[str, ...] = (),
    risk: RiskDecision | None = None,
    arguments_for: tuple[str, ...] = (),
    arguments_against: tuple[str, ...] = (),
) -> Decision:
    confidence = confidence_from_probability(
        probability, request.uncertainty
    )
    payload = {
        "symbol": request.symbol,
        "category": request.category,
        "action": action,
        "confidence": confidence,
        "probability": str(probability),
        "ev": str(ev),
        "ev_lower": str(ev_lower),
        "data_time_ms": request.data_time_ms,
        "now_ms": now_ms,
    }
    identifier = hashlib.sha256(
        json.dumps(
            payload, sort_keys=True, ensure_ascii=False, default=str
        ).encode("utf-8")
    ).hexdigest()[:24]

    return Decision(
        decision_id=identifier,
        created_at_ms=now_ms,
        symbol=request.symbol,
        category=request.category,
        action=action,
        confidence=confidence,
        probability=probability,
        expected_value=ev,
        expected_value_lower=ev_lower,
        horizon_minutes=request.horizon_minutes,
        data_time_ms=request.data_time_ms,
        data_age_ms=age,
        arguments_for=tuple(arguments_for),
        arguments_against=tuple(arguments_against),
        sources=tuple(request.sources),
        model_versions=tuple(
            (str(key), str(value))
            for key, value in request.model_versions.items()
        ),
        revision_conditions=_revision_conditions(request, action),
        reasons=tuple(reasons),
        risk=risk,
    )


def decide(
    request: DecisionRequest,
    account: AccountState | None = None,
    limits: RiskLimits | None = None,
) -> Decision:
    now_ms = (
        int(request.now_ms)
        if request.now_ms is not None
        else int(time.time() * 1000)
    )
    limits = limits or RiskLimits()
    account = account or AccountState(Decimal("1000"))
    arguments_for = list(request.arguments_for)
    arguments_against = list(request.arguments_against)

    try:
        probability = _decimal(request.p_win, "p_win")
        avg_win = _decimal(request.avg_win, "avg_win")
        avg_loss = _decimal(request.avg_loss, "avg_loss")
        costs = _decimal(request.costs, "costs")
        uncertainty = _decimal(request.uncertainty, "uncertainty")
        cost_uncertainty = _decimal(
            request.cost_uncertainty, "cost_uncertainty"
        )
        spread_rate = _decimal(request.spread_rate, "spread_rate")
        slippage_rate = (
            None
            if request.slippage_rate is None
            else _decimal(request.slippage_rate, "slippage_rate")
        )
    except (ValueError, TypeError) as error:
        reason = f"Некорректные входные данные: {error}"
        return _finish(
            request,
            now_ms=now_ms,
            action="NO_TRADE",
            probability=Decimal(0),
            ev=Decimal(0),
            ev_lower=Decimal(0),
            age=None,
            reasons=(reason,),
            arguments_against=(reason,),
        )

    if not 0 <= probability <= 1:
        reason = "Вероятность вне диапазона 0–1"
        return _finish(
            request,
            now_ms=now_ms,
            action="NO_TRADE",
            probability=Decimal(0),
            ev=Decimal(0),
            ev_lower=Decimal(0),
            age=None,
            reasons=(reason,),
            arguments_against=(reason,),
        )

    if (
        avg_win < 0 or avg_loss < 0 or costs < 0
        or uncertainty < 0 or uncertainty > 1
        or cost_uncertainty < 0
        or spread_rate < 0
        or (slippage_rate is not None and slippage_rate < 0)
    ):
        reason = "Отрицательные или невозможные параметры EV/издержек"
        return _finish(
            request,
            now_ms=now_ms,
            action="NO_TRADE",
            probability=probability,
            ev=Decimal(0),
            ev_lower=Decimal(0),
            age=None,
            reasons=(reason,),
            arguments_against=(reason,),
        )

    ev = expected_value(probability, avg_win, avg_loss, costs)
    probability_lower = max(
        Decimal(0), probability - uncertainty
    )
    ev_lower = expected_value(
        probability_lower,
        avg_win,
        avg_loss,
        costs + cost_uncertainty,
    )

    if request.data_time_ms is not None:
        age = now_ms - int(request.data_time_ms)
        if age < 0:
            reason = "Время рыночных данных в будущем"
            return _finish(
                request,
                now_ms=now_ms,
                action="WAIT",
                probability=probability,
                ev=ev,
                ev_lower=ev_lower,
                age=None,
                reasons=(reason,),
                arguments_for=tuple(arguments_for),
                arguments_against=tuple(arguments_against) + (reason,),
            )
    else:
        age = None

    if request.has_position:
        if request.category != "spot" or request.position_side != "long":
            reason = "SELL/HOLD допустимы только для имеющегося спота"
            return _finish(
                request,
                now_ms=now_ms,
                action="NO_TRADE",
                probability=probability,
                ev=ev,
                ev_lower=ev_lower,
                age=age,
                reasons=(reason,),
                arguments_for=tuple(arguments_for),
                arguments_against=tuple(arguments_against) + (reason,),
            )

        if request.exit_signal:
            action, reason = "EXIT", "Сработало условие выхода"
        elif request.sell_requested:
            action, reason = "SELL", "Закрытие имеющейся спотовой позиции"
        elif request.reduce_requested:
            action, reason = "REDUCE", "Частичное сокращение позиции"
        else:
            action, reason = "HOLD", "Позиция удерживается"

        arguments_for.append(reason)
        return _finish(
            request,
            now_ms=now_ms,
            action=action,
            probability=probability,
            ev=ev,
            ev_lower=ev_lower,
            age=age,
            reasons=(reason,),
            arguments_for=tuple(arguments_for),
            arguments_against=tuple(arguments_against),
        )

    if request.sell_requested:
        reason = "SELL допускается только для закрытия имеющегося спота"
        return _finish(
            request,
            now_ms=now_ms,
            action="NO_TRADE",
            probability=probability,
            ev=ev,
            ev_lower=ev_lower,
            age=age,
            reasons=(reason,),
            arguments_for=tuple(arguments_for),
            arguments_against=tuple(arguments_against) + (reason,),
        )

    if request.data_time_ms is None:
        reason = "Нет времени рыночных данных"
        return _finish(
            request,
            now_ms=now_ms,
            action="WAIT",
            probability=probability,
            ev=ev,
            ev_lower=ev_lower,
            age=age,
            reasons=(reason,),
            arguments_for=tuple(arguments_for),
            arguments_against=tuple(arguments_against) + (reason,),
        )

    if age is not None and age > limits.max_data_age_seconds * 1000:
        reason = (
            f"Устаревшие рыночные данные: {age / 1000:.1f} с "
            f"при лимите {limits.max_data_age_seconds} с"
        )
        return _finish(
            request,
            now_ms=now_ms,
            action="WAIT",
            probability=probability,
            ev=ev,
            ev_lower=ev_lower,
            age=age,
            reasons=(reason,),
            arguments_for=tuple(arguments_for),
            arguments_against=tuple(arguments_against) + (reason,),
        )

    if request.idea is None:
        reason = "Нет параметров сделки для риск-проверки"
        return _finish(
            request,
            now_ms=now_ms,
            action="NO_TRADE",
            probability=probability,
            ev=ev,
            ev_lower=ev_lower,
            age=age,
            reasons=(reason,),
            arguments_for=tuple(arguments_for),
            arguments_against=tuple(arguments_against) + (reason,),
        )

    idea = replace(
        request.idea,
        horizon_minutes=request.horizon_minutes,
        spread_rate=spread_rate,
        slippage_rate=(
            request.idea.slippage_rate
            if slippage_rate is None else slippage_rate
        ),
        data_age_ms=age,
    )
    risk = evaluate(idea, account, limits)
    reasons_list = []

    if ev_lower <= 0:
        reasons_list.append(
            "Нижняя оценка EV не выше нуля: "
            f"{ev_lower.quantize(Decimal('0.0001'))}"
        )

    if not risk.approved:
        reasons_list.extend(risk.reasons)

    if reasons_list:
        action = (
            "WAIT"
            if any("Устаревшие" in reason for reason in reasons_list)
            else "NO_TRADE"
        )
        arguments_against.extend(reasons_list)
        return _finish(
            request,
            now_ms=now_ms,
            action=action,
            probability=probability,
            ev=ev,
            ev_lower=ev_lower,
            age=age,
            reasons=tuple(reasons_list),
            risk=risk,
            arguments_for=tuple(arguments_for),
            arguments_against=tuple(arguments_against),
        )

    arguments_for.extend([
        "Нижняя оценка EV положительна",
        "Риск-проверка пройдена",
    ])
    return _finish(
        request,
        now_ms=now_ms,
        action="BUY",
        probability=probability,
        ev=ev,
        ev_lower=ev_lower,
        age=age,
        reasons=("Нижняя оценка EV положительна", "Риск-проверка пройдена"),
        risk=risk,
        arguments_for=tuple(arguments_for),
        arguments_against=tuple(arguments_against),
    )


def persist_decision(
    storage,
    decision: Decision | dict,
    checked_at_ms: int | None = None,
    stage: str = "pretrade",
) -> None:
    record = decision.to_dict() if isinstance(decision, Decision) else decision
    storage.save_trade_decision(record)

    risk = record.get("risk")

    if risk is not None:
        moment = (
            checked_at_ms
            if checked_at_ms is not None
            else int(record["created_at_ms"])
        )
        storage.save_risk_check(
            record["decision_id"], moment, risk, stage=stage
        )
