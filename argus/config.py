"""Загрузка и проверка конфигурации."""

import json
from pathlib import Path

from .domain import MARKET_CATEGORIES


def load_config(path: str) -> dict:
    config = json.loads(Path(path).read_text(encoding="utf-8"))
    validate_config(config)
    return config


def validate_config(config: dict) -> None:

    if config.get("trading_mode") != "paper":
        raise RuntimeError("Поддерживается только режим paper")

    if config.get("live_execution") is not False:
        raise RuntimeError("Реальное исполнение ордеров отключено")

    if config.get("max_leverage") != 1:
        raise RuntimeError("Допускается только плечо 1x")

    markets = config.get("markets")

    if not isinstance(markets, dict) or not markets:
        raise ValueError("Не заданы рынки")

    for category, symbols in markets.items():
        if category not in MARKET_CATEGORIES:
            raise ValueError(f"Неподдерживаемый рынок: {category}")

        if not isinstance(symbols, list) or not symbols:
            raise ValueError(f"Нет инструментов для рынка {category}")

    limit = config.get("candle_limit")

    if not isinstance(limit, int) or not 21 <= limit <= 999:
        raise ValueError("candle_limit должен быть между 21 и 999")
