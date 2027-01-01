"""Загрузка и проверка конфигурации."""

import json

from pathlib import Path

from .domain import MARKET_CATEGORIES
from .indicators import MIN_CANDLES
from .policy import ACTIVE_CATEGORY, ACTIVE_SYMBOLS
from .risk import RiskLimits


def load_config(path: str) -> dict:
    config = json.loads(Path(path).read_text(encoding="utf-8"))
    validate_config(config)
    return config


def validate_config(config: dict) -> None:

    if config.get("trading_mode") != "paper":
        raise RuntimeError("Поддерживается только режим paper")

    if config.get("live_execution") is not False:
        raise RuntimeError("Реальное исполнение ордеров отключено")

    for key in ("testnet_execution", "testnet_asset_management"):
        value = config.get(key)

        if value is not None and not isinstance(value, bool):
            raise ValueError(f"{key} должен быть true или false")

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

        if category == ACTIVE_CATEGORY:
            unknown = [
                symbol for symbol in symbols
                if symbol not in ACTIVE_SYMBOLS
            ]

            if unknown:
                raise ValueError(
                    "Допускаются только спотовые пары: "
                    + ", ".join(ACTIVE_SYMBOLS)
                )

    limit = config.get("candle_limit")

    if not isinstance(limit, int) or not MIN_CANDLES <= limit <= 999:
        raise ValueError(
            f"candle_limit должен быть между {MIN_CANDLES} и 999"
        )

    RiskLimits.from_config(config.get("risk", {}))

    _validate_external(config)


def _validate_external(config: dict) -> None:

    news = config.get("news")

    if news is not None:
        feeds = news.get("feeds")

        if not isinstance(feeds, list):
            raise ValueError("news.feeds должен быть списком")

        for feed in feeds:
            if (
                not isinstance(feed, dict)
                or not feed.get("source")
                or not str(feed.get("url", "")).startswith("http")
            ):
                raise ValueError("Некорректный RSS-источник")

        announcements = news.get("bybit_announcements")

        if announcements is not None:
            if not isinstance(announcements, dict):
                raise ValueError(
                    "news.bybit_announcements должен быть объектом"
                )

            enabled = announcements.get("enabled", False)
            locale = announcements.get("locale", "en-US")
            limit = announcements.get("limit", 10)
            source = announcements.get(
                "source", "bybit-announcements"
            )

            if not isinstance(enabled, bool):
                raise ValueError(
                    "bybit_announcements.enabled должен быть true или false"
                )

            if not isinstance(locale, str) or not locale:
                raise ValueError("Некорректная локаль объявлений Bybit")

            if (
                not isinstance(limit, int)
                or isinstance(limit, bool)
                or not 1 <= limit <= 50
            ):
                raise ValueError(
                    "Лимит объявлений Bybit должен быть от 1 до 50"
                )

            if not isinstance(source, str) or not source:
                raise ValueError("Некорректный источник объявлений Bybit")

    currencies = config.get("currencies")

    if currencies is not None:
        quotes = currencies.get("quotes")

        if (
            not isinstance(quotes, list)
            or not quotes
            or not currencies.get("base")
        ):
            raise ValueError("Некорректные настройки валют")

    indices = config.get("indices")

    if indices is not None:
        symbols = indices.get("symbols")

        if not isinstance(symbols, list) or not symbols:
            raise ValueError("Некорректные настройки индексов")

    agents = config.get("agents")

    if agents is not None:
        models = agents.get("models")

        if not isinstance(models, dict) or not all(
            models.get(role) for role in ("analyst", "critic", "verifier")
        ):
            raise ValueError("Не заданы модели всех агентов")

    equity = config.get("paper_equity")

    if equity is not None and (
        not isinstance(equity, (int, float)) or equity <= 0
    ):
        raise ValueError("paper_equity должен быть положительным")

    paper = config.get("paper")

    if paper is not None:
        for key in (
            "evaluation_interval_minutes",
            "evaluation_limit",
            "pending_ttl_hours",
            "min_calibration_samples",
        ):
            value = paper.get(key)

            if value is not None and (
                not isinstance(value, int) or value <= 0
            ):
                raise ValueError(f"Некорректный параметр paper.{key}")

    backtest = config.get("backtest")

    if backtest is not None:
        horizon = backtest.get("horizon_days", 7)

        if not isinstance(horizon, int) or not 1 <= horizon <= 14:
            raise ValueError("backtest.horizon_days должен быть 1-14")

        for key in (
            "interval_minutes",
            "history_limit",
            "min_history",
            "min_calibration_samples",
        ):
            value = backtest.get(key)

            if value is not None and (
                not isinstance(value, int) or value <= 0
            ):
                raise ValueError(f"Некорректный параметр backtest.{key}")
