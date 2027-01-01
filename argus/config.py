"""Загрузка и проверка конфигурации."""

import json

from datetime import datetime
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

    macro = config.get("macro")

    if macro is not None:
        if not isinstance(macro, dict):
            raise ValueError("macro должен быть объектом")

        enabled = macro.get("enabled", False)

        if not isinstance(enabled, bool):
            raise ValueError("macro.enabled должен быть true или false")

        if macro.get("provider") != "fred":
            raise ValueError("Поддерживается только макроисточник FRED")

        series = macro.get("series")

        if not isinstance(series, list) or not series:
            raise ValueError("macro.series должен быть непустым списком")

        seen = set()

        for entry in series:
            if not isinstance(entry, dict):
                raise ValueError("Некорректный ряд FRED")

            raw_id = entry.get("id")
            raw_category = entry.get("category")

            if (
                not isinstance(raw_id, str)
                or not raw_id.strip()
                or not isinstance(raw_category, str)
                or not raw_category.strip()
            ):
                raise ValueError("Некорректный ряд FRED")

            series_id = raw_id.strip()

            if series_id in seen:
                raise ValueError(f"Дублируется ряд FRED: {series_id}")

            seen.add(series_id)

        for name in (
            "observation_start", "realtime_start", "realtime_end"
        ):
            value = macro.get(name, "")

            if not isinstance(value, str):
                raise ValueError(f"macro.{name} должен быть строкой")

            if value:
                try:
                    datetime.strptime(value, "%Y-%m-%d")
                except ValueError as error:
                    raise ValueError(
                        f"macro.{name} должен быть в формате YYYY-MM-DD"
                    ) from error

    maintenance = config.get("maintenance")

    if maintenance is not None:
        if not isinstance(maintenance, dict):
            raise ValueError("maintenance должен быть объектом")

        retention_days = maintenance.get("stream_retention_days", 30)

        if (
            not isinstance(retention_days, (int, float))
            or isinstance(retention_days, bool)
            or retention_days < 0
        ):
            raise ValueError(
                "maintenance.stream_retention_days должен быть >= 0"
            )

        min_free_mb = maintenance.get("min_free_mb", 100)

        if (
            not isinstance(min_free_mb, (int, float))
            or isinstance(min_free_mb, bool)
            or min_free_mb <= 0
        ):
            raise ValueError(
                "maintenance.min_free_mb должен быть положительным"
            )

        for key, minimum in (
            ("backup_keep", 1),
            ("log_max_bytes", 1),
            ("log_backup_count", 0),
        ):
            value = maintenance.get(key)

            if value is not None and (
                not isinstance(value, int)
                or isinstance(value, bool)
                or value < minimum
            ):
                raise ValueError(
                    f"maintenance.{key} должен быть >= {minimum}"
                )

        for key in (
            "backup_directory", "archive_directory", "log_file"
        ):
            value = maintenance.get(key)

            if value is not None and (
                not isinstance(value, str) or not value.strip()
            ):
                raise ValueError(f"maintenance.{key} должен быть строкой")

    quality = config.get("quality")

    if quality is not None:
        if not isinstance(quality, dict):
            raise ValueError("quality должен быть объектом")

        for key in (
            "outlier_percent",
            "stale_after_intervals",
            "stream_stale_after_seconds",
        ):
            value = quality.get(key)

            if value is not None and (
                not isinstance(value, (int, float))
                or isinstance(value, bool)
                or value <= 0
            ):
                raise ValueError(
                    f"quality.{key} должен быть положительным числом"
                )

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

        roles = (
            "macro", "news", "technical",
            "quant", "critic", "aggregator",
        )
        legacy_ok = all(
            isinstance(models, dict) and models.get(role)
            for role in ("analyst", "critic", "verifier")
        )
        new_ok = all(
            isinstance(models, dict) and models.get(role)
            for role in roles
        )
        if not (new_ok or legacy_ok):
            raise ValueError("Не заданы модели всех агентов")

        for key in ("daily_cost_limit_usd", "cost_per_call_usd"):
            value = agents.get(key)
            if value is not None and (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or value <= 0
            ):
                raise ValueError(f"Некорректный параметр agents.{key}")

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
        horizon = backtest.get("horizon_minutes", 240)

        if not isinstance(horizon, int) or not 1 <= horizon <= 240:
            raise ValueError("backtest.horizon_minutes должен быть 1-240")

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
