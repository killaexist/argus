"""Жёсткие правила риска. Потолки заданы в коде и не ослабляются конфигом."""

from dataclasses import dataclass, fields
from decimal import ROUND_DOWN, Decimal
from typing import Any

from .policy import ACTIVE_SYMBOLS, is_active, is_tradable


MAX_HORIZON_MINUTES = 240
FUNDING_INTERVAL_MINUTES = 480

HARD_CAPS = {
    "risk_per_trade": Decimal("0.005"),
    "max_position_share": Decimal("0.20"),
    "max_open_positions": 5,
    "daily_loss_limit": Decimal("0.02"),
    "weekly_loss_limit": Decimal("0.05"),
    "monthly_loss_limit": Decimal("0.10"),
    "max_drawdown_limit": Decimal("0.10"),
    "max_total_exposure": Decimal("0.30"),
    "max_spread": Decimal("0.0010"),
    "max_slippage": Decimal("0.0020"),
    "max_data_age_seconds": 10,
}

MIN_FLOORS = {
    "min_reward_risk": Decimal("1.2"),
    "spot_fee": Decimal("0.001"),
    "linear_fee": Decimal("0.00055"),
    "slippage": Decimal("0.0002"),
    "max_slippage": Decimal("0.0002"),
    "min_order_value": Decimal("5"),
}


@dataclass(frozen=True, slots=True)
class RiskLimits:
    risk_per_trade: Decimal = Decimal("0.005")
    max_position_share: Decimal = Decimal("0.20")
    max_open_positions: int = 3
    daily_loss_limit: Decimal = Decimal("0.02")
    weekly_loss_limit: Decimal = Decimal("0.05")
    monthly_loss_limit: Decimal = Decimal("0.10")
    max_drawdown_limit: Decimal = Decimal("0.10")
    max_total_exposure: Decimal = Decimal("0.30")
    max_spread: Decimal = Decimal("0.0010")
    min_reward_risk: Decimal = Decimal("1.5")
    spot_fee: Decimal = Decimal("0.001")
    linear_fee: Decimal = Decimal("0.00055")
    slippage: Decimal = Decimal("0.0005")
    max_slippage: Decimal = Decimal("0.0020")
    max_data_age_seconds: int = 10
    min_order_value: Decimal = Decimal("5")

    def __post_init__(self):
        for field in fields(self):
            name = field.name
            value = getattr(self, name)

            if not Decimal(value).is_finite() or value <= 0:
                raise ValueError(f"Некорректный лимит: {name}")

            if name in HARD_CAPS and value > HARD_CAPS[name]:
                raise ValueError(f"Лимит {name} выше допустимого")

            if name in MIN_FLOORS and value < MIN_FLOORS[name]:
                raise ValueError(f"Лимит {name} ниже допустимого")

        if self.max_slippage < self.slippage:
            raise ValueError(
                "Лимит max_slippage не может быть ниже slippage"
            )

    @classmethod
    def from_config(cls, data: dict) -> "RiskLimits":
        known = {field.name for field in fields(cls)}

        if set(data) - known:
            raise ValueError("Неизвестные параметры риска")

        int_fields = {"max_open_positions", "max_data_age_seconds"}
        values: dict[str, Any] = {
            key: int(value) if key in int_fields
            else Decimal(str(value))
            for key, value in data.items()
        }
        return cls(**values)


@dataclass(frozen=True, slots=True)
class TradeIdea:
    symbol: str
    category: str
    side: str
    entry: Decimal
    stop: Decimal
    target: Decimal
    horizon_minutes: int
    funding_rate: Decimal = Decimal(0)
    spread_rate: Decimal = Decimal(0)
    slippage_rate: Decimal | None = None
    data_age_ms: int | None = None


@dataclass(frozen=True, slots=True)
class AccountState:
    equity: Decimal
    exposure: Decimal = Decimal(0)
    open_positions: int = 0
    daily_pnl: Decimal = Decimal(0)
    monthly_pnl: Decimal = Decimal(0)
    weekly_pnl: Decimal = Decimal(0)
    peak_equity: Decimal | None = None


@dataclass(frozen=True, slots=True)
class RiskDecision:
    approved: bool
    reasons: tuple[str, ...]
    quantity: Decimal = Decimal(0)
    position_value: Decimal = Decimal(0)
    max_loss: Decimal = Decimal(0)
    net_profit: Decimal = Decimal(0)
    reward_risk: Decimal = Decimal(0)
    safe_action: str = "NO_TRADE"


def _reject(*reasons: str) -> RiskDecision:
    return RiskDecision(False, reasons)


def evaluate(
    idea: TradeIdea,
    account: AccountState,
    limits: RiskLimits,
) -> RiskDecision:

    numbers = (
        idea.entry, idea.stop, idea.target, idea.funding_rate,
        idea.spread_rate,
        account.equity, account.exposure,
        account.daily_pnl, account.monthly_pnl,
        account.weekly_pnl,
    )

    if not all(value.is_finite() for value in numbers):
        return _reject("Нечисловые значения")

    slippage_rate = (
        limits.slippage
        if idea.slippage_rate is None else idea.slippage_rate
    )

    if not slippage_rate.is_finite() or slippage_rate < 0:
        return _reject("Некорректное проскальзывание")

    if idea.spread_rate < 0:
        return _reject("Некорректный спред")

    if min(idea.entry, idea.stop, idea.target, account.equity) <= 0:
        return _reject("Цены и капитал должны быть положительными")

    if account.peak_equity is not None and (
        not account.peak_equity.is_finite()
        or account.peak_equity <= 0
    ):
        return _reject("Некорректный пик капитала")

    if idea.data_age_ms is not None and idea.data_age_ms < 0:
        return _reject("Некорректный возраст данных")

    if not is_active(idea.symbol, idea.category):
        if idea.category == "linear":
            return _reject("Деривативы заморожены: только спот")
        if idea.category not in ("spot", "linear"):
            return _reject("Неподдерживаемый рынок")
        return _reject(
            "Инструмент вне активного списка: "
            + ", ".join(ACTIVE_SYMBOLS)
        )

    if idea.side != "buy":
        return _reject("Короткая позиция на споте невозможна")

    if not is_tradable(idea.symbol, idea.category, idea.side):
        return _reject("Допускаются только покупки на споте")

    direction = 1

    if not (
        (idea.entry - idea.stop) * direction > 0
        and (idea.target - idea.entry) * direction > 0
    ):
        return _reject("Стоп или цель расположены неверно")

    reasons = []

    if not 1 <= idea.horizon_minutes <= MAX_HORIZON_MINUTES:
        reasons.append("Горизонт вне диапазона 1–240 минут (4 ч)")

    if idea.data_age_ms is not None and (
        idea.data_age_ms > limits.max_data_age_seconds * 1000
    ):
        reasons.append("Устаревшие рыночные данные")

    if idea.spread_rate > limits.max_spread:
        reasons.append("Спред выше лимита")

    if slippage_rate > limits.max_slippage:
        reasons.append("Проскальзывание выше лимита")

    if account.open_positions >= limits.max_open_positions:
        reasons.append("Достигнут лимит открытых позиций")

    if -account.daily_pnl >= account.equity * limits.daily_loss_limit:
        reasons.append("Сработал дневной лимит убытка")

    if -account.weekly_pnl >= account.equity * limits.weekly_loss_limit:
        reasons.append("Сработал недельный лимит убытка")

    if -account.monthly_pnl >= account.equity * limits.monthly_loss_limit:
        reasons.append("Сработал месячный лимит убытка")

    if account.peak_equity is not None:
        drawdown = (
            (account.peak_equity - account.equity)
            / account.peak_equity
        )
        if drawdown >= limits.max_drawdown_limit:
            reasons.append("Сработал лимит максимальной просадки")

    exposure_limit = account.equity * limits.max_total_exposure

    if account.exposure >= exposure_limit:
        reasons.append("Достигнут лимит суммарной экспозиции")

    fee = limits.spot_fee if idea.category == "spot" else limits.linear_fee
    funding = Decimal(0)

    if idea.category == "linear":
        adverse = max(idea.funding_rate * direction, Decimal(0))
        periods = (
            Decimal(max(idea.horizon_minutes, 0))
            / Decimal(FUNDING_INTERVAL_MINUTES)
        )
        funding = adverse * periods

    cost_rate = fee + slippage_rate + idea.spread_rate
    stop_cost = (idea.entry + idea.stop) * cost_rate + idea.entry * funding
    target_cost = (
        (idea.entry + idea.target) * cost_rate + idea.entry * funding
    )
    unit_loss = abs(idea.entry - idea.stop) + stop_cost
    unit_profit = abs(idea.target - idea.entry) - target_cost
    reward_risk = unit_profit / unit_loss

    if reward_risk < limits.min_reward_risk:
        reasons.append("Недостаточная прибыль/риск с учётом издержек")

    free = max(account.equity - account.exposure, Decimal(0))
    exposure_room = max(exposure_limit - account.exposure, Decimal(0))
    max_value = min(
        account.equity * limits.max_position_share,
        free,
        exposure_room,
    )
    quantity = min(
        account.equity * limits.risk_per_trade / unit_loss,
        max_value / (idea.entry * (1 + cost_rate)),
    ).quantize(Decimal("0.000001"), rounding=ROUND_DOWN)
    value = quantity * idea.entry

    if value < limits.min_order_value:
        reasons.append("Позиция меньше минимального ордера")

    if reasons:
        safe_action = (
            "WAIT"
            if any("Устаревшие" in reason for reason in reasons)
            else "NO_TRADE"
        )
        return RiskDecision(
            False, tuple(reasons),
            reward_risk=reward_risk, safe_action=safe_action,
        )

    return RiskDecision(
        True,
        (),
        quantity=quantity,
        position_value=value,
        max_loss=quantity * unit_loss,
        net_profit=quantity * unit_profit,
        reward_risk=reward_risk,
    )
