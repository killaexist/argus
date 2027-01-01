"""Реестр экспериментов и учёт множественного тестирования."""

import hashlib
import json
import time

from . import __version__
from .domain import Candle


def canonical_json(value: object) -> str:
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        default=str,
        separators=(",", ":"),
    )


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def config_fingerprint(config: dict) -> str:
    return sha256_text(canonical_json(config))


def data_fingerprint(
    candles_by_key: dict[tuple[str, str], list[Candle]]
) -> str:
    parts = []

    for key in sorted(candles_by_key, key=lambda item: str(item)):
        symbol, category = key if len(key) == 2 else (str(key), "")
        candles = sorted(
            candles_by_key[key],
            key=lambda candle: candle.timestamp_ms,
        )
        parts.append(f"{category}|{symbol}|{len(candles)}")

        for candle in candles:
            parts.append("|".join(str(value) for value in (
                candle.timestamp_ms,
                candle.interval,
                candle.open,
                candle.high,
                candle.low,
                candle.close,
                candle.volume,
                candle.turnover,
                candle.available_at_ms,
            )))

    return sha256_text("\n".join(parts))


def extract_metrics(result: dict | None) -> dict:
    if not isinstance(result, dict):
        return {}

    if isinstance(result.get("summary"), dict):
        keys = (
            "summary", "monthly", "calibration",
            "interval_minutes", "symbols", "execution",
        )
        return {
            key: result[key] for key in keys if key in result
        }

    return {
        key: value for key, value in result.items()
        if key not in ("trades", "folds")
    }


def register_experiment(
    storage,
    result: dict | None = None,
    config: dict | None = None,
    strategy: str = "trend_rules",
    now_ms: int | None = None,
    parameters: dict | None = None,
    error: str | None = None,
    data_version: str = "unknown",
    experiment_id: str | None = None,
) -> dict:
    moment = now_ms if now_ms is not None else int(time.time() * 1000)
    config_hash = config_fingerprint(config or {})
    metrics = extract_metrics(result)
    status = "failed" if error else "ok"
    error_text = str(error) if error else ""
    identifier = experiment_id or sha256_text(canonical_json({
        "strategy": strategy,
        "data_version": data_version,
        "config_hash": config_hash,
        "status": status,
        "moment": moment,
        "metrics": metrics,
        "error": error_text,
    }))[:24]
    record = {
        "experiment_id": identifier,
        "created_at_ms": moment,
        "strategy": strategy,
        "status": status,
        "code_version": __version__,
        "data_version": data_version,
        "config_hash": config_hash,
        "parameters": parameters or {},
        "metrics": metrics,
        "error": error_text,
    }
    storage.save_experiment(record)
    return record


def register_backtest_experiment(
    storage,
    candles_by_key: dict,
    result: dict | None,
    config: dict,
    strategy: str = "trend_rules",
    now_ms: int | None = None,
    error: str | None = None,
) -> dict:
    return register_experiment(
        storage,
        result=result,
        config=config,
        strategy=strategy,
        now_ms=now_ms,
        parameters={
            "breakeven": "ok" if not error else "failed",
            "symbols": sorted(
                f"{category}:{symbol}"
                for symbol, category in candles_by_key
            ),
        },
        error=error,
        data_version=data_fingerprint(candles_by_key),
        experiment_id=None if error is None else None,
    )


def register_failed_experiment(
    storage,
    config: dict,
    error: object,
    strategy: str = "trend_rules",
    now_ms: int | None = None,
    data_version: str = "unknown",
    parameters: dict | None = None,
) -> dict:
    return register_experiment(
        storage,
        result=None,
        config=config,
        strategy=strategy,
        now_ms=now_ms,
        parameters=parameters,
        error=str(error),
        data_version=data_version,
    )


def multiple_testing_correction(
    alpha: float = 0.05,
    tests_count: int = 1,
    method: str = "bonferroni",
) -> dict:
    if not 0.0 < alpha < 1.0:
        raise ValueError("alpha должен быть между 0 и 1")

    if tests_count < 0:
        raise ValueError("Число тестов не может быть отрицательным")

    if method != "bonferroni":
        raise ValueError("Поддерживается только bonferroni")

    effective = max(1, tests_count)
    return {
        "method": method,
        "alpha": alpha,
        "tests": effective,
        "adjusted_alpha": round(alpha / effective, 8),
    }


def experiment_summary(storage, alpha: float = 0.05) -> dict:
    records = storage.load_experiments(100_000)
    failed = sum(
        1 for record in records if record["status"] == "failed"
    )
    total = len(records)
    correction = multiple_testing_correction(
        alpha=alpha, tests_count=total
    )
    return {
        "total": total,
        "ok": total - failed,
        "failed": failed,
        "multiple_testing": correction,
    }
