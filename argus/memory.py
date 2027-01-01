"""Память: снимки данных, версии моделей и поиск похожих случаев."""

import hashlib
import json
import math
import time

from . import __version__


def canonical_json(value: object) -> str:
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True,
        default=str, separators=(",", ":"),
    )


def snapshot_id(payload: object, created_at_ms: int) -> str:
    raw = canonical_json(payload) + f"|{int(created_at_ms)}"
    return "snap-" + hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


def record_snapshot(
    storage,
    payload: dict,
    now_ms: int,
    symbol: str,
    category: str,
    available_at_ms: int | None = None,
) -> str:
    moment = int(now_ms)
    available = (
        moment if available_at_ms is None else int(available_at_ms)
    )
    identifier = snapshot_id(payload, moment)
    storage.save_data_snapshot({
        "snapshot_id": identifier,
        "created_at_ms": moment,
        "available_at_ms": available,
        "symbol": symbol,
        "category": category,
        "payload": payload,
    })
    return identifier


def record_model_version(
    storage,
    model_name: str,
    version: str,
    now_ms: int | None = None,
    parameters: dict | None = None,
    metrics: dict | None = None,
) -> None:
    moment = now_ms if now_ms is not None else int(time.time() * 1000)
    storage.save_model_version({
        "model_name": model_name,
        "version": version,
        "created_at_ms": int(moment),
        "parameters": parameters or {},
        "metrics": metrics or {},
    })


def record_default_model_versions(
    storage,
    now_ms: int | None = None,
    agent_models: dict | None = None,
) -> None:
    moment = now_ms if now_ms is not None else int(time.time() * 1000)
    for name in ("rules", "logistic"):
        record_model_version(
            storage, name, __version__, moment
        )
    try:
        import lightgbm  # noqa: F401
        import numpy  # noqa: F401
        lgb_version = getattr(lightgbm, "__version__", __version__)
        record_model_version(
            storage, "lightgbm", str(lgb_version), moment
        )
    except ImportError:
        pass
    if isinstance(agent_models, dict):
        for role, model in agent_models.items():
            record_model_version(
                storage, f"agent:{role}", str(model), moment
            )


def _flatten_numeric(
    value: object,
    prefix: str = "",
) -> dict[str, float]:
    result: dict[str, float] = {}

    if isinstance(value, dict):
        for key, item in value.items():
            name = f"{prefix}.{key}" if prefix else str(key)
            result.update(_flatten_numeric(item, name))
    elif isinstance(value, (int, float)) and not isinstance(value, bool):
        number = float(value)
        if math.isfinite(number):
            result[prefix] = number

    return result


def _features(payload: object) -> dict[str, float]:
    if not isinstance(payload, dict):
        return {}
    source = payload.get("features", payload)
    return _flatten_numeric(source)


def similar_cases(
    storage,
    features: object,
    as_of_ms: int,
    limit: int = 5,
    symbol: str | None = None,
    category: str | None = None,
) -> list[dict]:
    if isinstance(as_of_ms, bool) or not isinstance(as_of_ms, int):
        raise ValueError("as_of_ms должен быть целым")

    if limit <= 0:
        raise ValueError("limit должен быть положительным")

    query = _flatten_numeric(features)

    if not query:
        return []

    rows = storage.load_data_snapshots_until(
        as_of_ms, symbol=symbol, category=category
    )
    matches = []

    for row in rows:
        candidate = _features(row.get("payload"))
        common = sorted(set(query) & set(candidate))

        if not common:
            continue

        distance = math.sqrt(sum(
            (query[key] - candidate[key]) ** 2 for key in common
        ))
        matches.append({
            "snapshot_id": row["snapshot_id"],
            "distance": round(distance, 8),
            "available_at_ms": row["available_at_ms"],
            "symbol": row["symbol"],
            "category": row["category"],
            "features": {
                key: candidate[key] for key in common
            },
            "common_features": len(common),
        })

    matches.sort(key=lambda item: (
        item["distance"], item["snapshot_id"]
    ))
    return matches[:limit]
