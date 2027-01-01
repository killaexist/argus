"""Champion/Challenger: смена рабочей стратегии только с подтверждением."""

import time


def _metric_value(metrics: dict, name: str):
    if name not in metrics:
        raise ValueError(f"Нет метрики {name}")

    try:
        value = float(metrics[name])
    except (TypeError, ValueError) as error:
        raise ValueError(f"Некорректная метрика {name}") from error

    if value != value or value in (float("inf"), float("-inf")):
        raise ValueError(f"Некорректная метрика {name}")

    return value


def current_champion(storage) -> dict | None:
    return storage.load_champion()


def ensure_champion(
    storage,
    name: str = "rules_v1",
    experiment_id: str = "initial",
    metrics: dict | None = None,
    approved_by: str = "system",
    now_ms: int | None = None,
) -> dict:
    existing = current_champion(storage)

    if existing is not None:
        return existing

    if not isinstance(name, str) or not name.strip():
        raise ValueError("Не задано имя чемпиона")

    moment = now_ms if now_ms is not None else int(time.time() * 1000)
    record = {
        "champion_name": name.strip(),
        "experiment_id": experiment_id,
        "metrics": metrics or {},
        "approved_by": approved_by,
        "updated_at_ms": moment,
    }
    storage.save_champion(record)
    return record


def propose_challenger(
    storage,
    name: str,
    experiment_id: str,
    metrics: dict,
    now_ms: int | None = None,
    require_better: bool = True,
    metric: str = "log_loss",
) -> dict:
    if not isinstance(name, str) or not name.strip():
        raise ValueError("Не задано имя challenger")

    if not isinstance(experiment_id, str) or not experiment_id.strip():
        raise ValueError("Не задан эксперимент")

    if not isinstance(metrics, dict):
        raise ValueError("Метрики должны быть объектом")

    champion = current_champion(storage)

    if champion is not None and require_better:
        challenger_value = _metric_value(metrics, metric)
        champion_value = _metric_value(
            champion.get("metrics", {}), metric
        )
        if challenger_value >= champion_value:
            raise ValueError(
                "Challenger не лучше действующего чемпиона"
            )

    moment = now_ms if now_ms is not None else int(time.time() * 1000)
    proposal_id = storage.save_challenger({
        "name": name.strip(),
        "experiment_id": experiment_id.strip(),
        "metrics": metrics,
        "status": "pending",
        "created_at_ms": moment,
    })
    return storage.load_challenger(proposal_id)


def approve_challenger(
    storage,
    proposal_id: int,
    approved_by: str,
    confirmation: str,
    now_ms: int | None = None,
) -> dict:
    if confirmation != "CONFIRM":
        raise ValueError("Введите CONFIRM для смены чемпиона")

    if not isinstance(approved_by, str) or not approved_by.strip():
        raise ValueError("Не указан владелец, подтвердивший смену")

    proposal = storage.load_challenger(proposal_id)

    if proposal is None:
        raise ValueError("Предложение challenger не найдено")

    if proposal["status"] != "pending":
        raise ValueError("Предложение уже рассмотрено")

    moment = now_ms if now_ms is not None else int(time.time() * 1000)
    record = {
        "champion_name": proposal["name"],
        "experiment_id": proposal["experiment_id"],
        "metrics": proposal["metrics"],
        "approved_by": approved_by.strip(),
        "updated_at_ms": moment,
    }
    storage.update_challenger(
        proposal_id,
        "accepted",
        decided_at_ms=moment,
        decided_by=approved_by.strip(),
    )
    storage.save_champion(record)
    return current_champion(storage) or record


def reject_challenger(
    storage,
    proposal_id: int,
    reason: str = "",
    now_ms: int | None = None,
) -> dict:
    proposal = storage.load_challenger(proposal_id)

    if proposal is None:
        raise ValueError("Предложение challenger не найдено")

    if proposal["status"] != "pending":
        raise ValueError("Предложение уже рассмотрено")

    moment = now_ms if now_ms is not None else int(time.time() * 1000)
    storage.update_challenger(
        proposal_id,
        "rejected",
        decided_at_ms=moment,
        reason=reason,
    )
    updated = storage.load_challenger(proposal_id)

    if updated is None:
        raise RuntimeError("Не удалось обновить предложение")

    return updated


def list_challengers(storage, limit: int = 100) -> list[dict]:
    return storage.list_challengers(limit=limit)
