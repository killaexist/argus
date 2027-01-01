"""Kill switch: ручная и автоматическая остановка новых входов."""

import json
import time

from dataclasses import dataclass

from .risk import AccountState, RiskLimits


ALLOWED_REASONS = {
    "manual",
    "loss_limit",
    "connection_lost",
    "position_mismatch",
    "data_corruption",
}

DEFAULT_MAX_STREAM_AGE_MS = 60_000


@dataclass(frozen=True, slots=True)
class KillSwitchState:
    active: bool
    reason: str
    triggered_by: str
    updated_at_ms: int

    def to_dict(self) -> dict:
        return {
            "active": self.active,
            "reason": self.reason,
            "triggered_by": self.triggered_by,
            "updated_at_ms": self.updated_at_ms,
        }


def _state(record: dict) -> KillSwitchState:
    return KillSwitchState(
        active=bool(record.get("active")),
        reason=str(record.get("reason", "")),
        triggered_by=str(record.get("triggered_by", "")),
        updated_at_ms=int(record.get("updated_at_ms", 0)),
    )


def get_state(storage) -> KillSwitchState:
    record = storage.load_kill_switch()

    if record is None:
        return KillSwitchState(False, "", "", 0)

    return _state(record)


def is_active(storage) -> bool:
    return get_state(storage).active


def entry_block_reason(storage) -> str | None:
    state = get_state(storage)

    if not state.active:
        return None

    return (
        f"Kill switch активен: {state.reason} "
        f"({state.triggered_by})"
    )


def trigger(
    storage,
    reason: str,
    triggered_by: str,
    now_ms: int | None = None,
    details: dict | None = None,
) -> KillSwitchState:
    if reason not in ALLOWED_REASONS:
        raise ValueError("Недопустимая причина kill switch")

    if not isinstance(triggered_by, str) or not triggered_by.strip():
        raise ValueError("Не указан инициатор kill switch")

    moment = now_ms if now_ms is not None else int(time.time() * 1000)
    actor = triggered_by.strip()
    storage.save_kill_switch(True, reason, actor, moment)
    storage.save_audit_log(
        "kill_switch_enabled",
        actor,
        {"reason": reason, **(details or {})},
        moment,
    )
    storage.save_audit_log(
        "kill_switch_notification", actor,
        {"reason": reason}, moment,
    )
    return get_state(storage)


def reset(
    storage,
    actor: str,
    confirmation: str,
    now_ms: int | None = None,
) -> KillSwitchState:
    if confirmation != "CONFIRM":
        raise ValueError("Введите CONFIRM для снятия kill switch")

    if not isinstance(actor, str) or not actor.strip():
        raise ValueError("Не указан инициатор снятия kill switch")

    moment = now_ms if now_ms is not None else int(time.time() * 1000)
    storage.save_kill_switch(False, "", actor.strip(), moment)
    storage.save_audit_log(
        "kill_switch_disabled", actor.strip(), {}, moment
    )
    return get_state(storage)


def check_loss_limits(
    account: AccountState,
    limits: RiskLimits,
) -> bool:
    if -account.daily_pnl >= account.equity * limits.daily_loss_limit:
        return True
    if -account.weekly_pnl >= account.equity * limits.weekly_loss_limit:
        return True
    if -account.monthly_pnl >= account.equity * limits.monthly_loss_limit:
        return True
    if account.peak_equity is not None and account.peak_equity > 0:
        drawdown = (
            (account.peak_equity - account.equity)
            / account.peak_equity
        )
        if drawdown >= limits.max_drawdown_limit:
            return True
    return False


def check_connection(
    last_message_ms: int | None,
    now_ms: int,
    max_age_ms: int = DEFAULT_MAX_STREAM_AGE_MS,
) -> bool:
    if last_message_ms is None:
        return True
    return now_ms - last_message_ms > max_age_ms


def check_position_mismatch(
    local_positions: list,
    exchange_positions: list,
) -> bool:
    def normalize(items: list) -> str:
        return json.dumps(
            items, sort_keys=True, ensure_ascii=False, default=str
        )

    return normalize(local_positions) != normalize(exchange_positions)


def evaluate_triggers(
    storage,
    *,
    account: AccountState | None = None,
    limits: RiskLimits | None = None,
    last_stream_ms: int | None = None,
    now_ms: int | None = None,
    local_positions: list | None = None,
    exchange_positions: list | None = None,
    data_corrupted: bool = False,
    max_stream_age_ms: int = DEFAULT_MAX_STREAM_AGE_MS,
) -> KillSwitchState:
    moment = now_ms if now_ms is not None else int(time.time() * 1000)
    reasons = []

    if account is not None:
        active_limits = limits or RiskLimits()
        if check_loss_limits(account, active_limits):
            reasons.append("loss_limit")

    if last_stream_ms is not None and check_connection(
        last_stream_ms, moment, max_age_ms=max_stream_age_ms
    ):
        reasons.append("connection_lost")

    if (
        local_positions is not None
        and exchange_positions is not None
        and check_position_mismatch(
            local_positions, exchange_positions
        )
    ):
        reasons.append("position_mismatch")

    if data_corrupted:
        reasons.append("data_corruption")

    state = get_state(storage)

    if state.active or not reasons:
        return state

    return trigger(
        storage,
        reasons[0],
        "risk_engine",
        now_ms=moment,
        details={"reasons": reasons},
    )
