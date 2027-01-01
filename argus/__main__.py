"""Точка входа ARGUS CORE."""

import argparse
import json
import sys
import time

from decimal import Decimal

from . import __version__
from .agents import run_pipeline
from .analytics import analyze, analyze_derivatives
from .assets import account_overview
from .backtest import run_backtest
from .bybit import BybitCollector
from .bybit_auth import BybitTestnetClient
from .config import load_config
from .execution import execute_signals, testnet_status
from .experiments import (
    register_backtest_experiment,
    register_failed_experiment,
)
from .external import ExternalCollector
from .indicators import build_features
from .kill_switch import evaluate_triggers
from .kill_switch import get_state as get_kill_switch_state
from .logs import configure_logging, log_event
from .notifications import notify
from .paper import PaperEngine, write_monthly_reports
from .quality import build_quality_report
from .regime import classify_regime
from .reports import export_report
from .retention import purge_old_stream_data
from .risk import RiskLimits
from .storage import SQLiteRepository


def collect_candles(
    args, config, storage, collector, category, symbol, interval=None
):
    interval = int(interval or config["interval_minutes"])
    limit = int(config["candle_limit"])

    if args.offline:
        return storage.load(symbol, interval, limit, category)

    candles = collector.fetch(symbol, interval, limit, category)

    if not candles:
        raise RuntimeError("Нет закрытых свечей")

    storage.save(candles)
    return candles


def collect_derivatives(args, config, storage, collector, symbol):
    interval = int(config["interval_minutes"])
    funding_limit = int(config.get("funding_limit", 30))
    oi_limit = int(config.get("open_interest_limit", 50))
    oi_interval = collector.open_interest_interval(interval)

    if args.offline:
        funding = storage.load_funding(symbol, funding_limit)
        open_interest = storage.load_open_interest(
            symbol, oi_interval, oi_limit
        )
    else:
        funding = collector.fetch_funding(symbol, funding_limit)
        open_interest = collector.fetch_open_interest(
            symbol, interval, oi_limit
        )
        storage.save_funding(funding)
        storage.save_open_interest(open_interest)

    return analyze_derivatives(funding, open_interest)


def collect_features(
    args, config, storage, collector, category, symbol, base_candles
):
    features = {
        str(config["interval_minutes"]): {
            **build_features(base_candles),
            "regime": classify_regime(base_candles),
        }
    }

    for interval in config.get("timeframes", []):
        candles = collect_candles(
            args, config, storage, collector, category, symbol, interval
        )
        features[str(interval)] = {
            **build_features(candles),
            "regime": classify_regime(candles),
        }

    return features


def collect_external(args, config, storage, collector, errors):
    now_ms = int(time.time() * 1000)

    news_config = config.get("news", {})
    feeds = news_config.get("feeds", [])
    limit_per_feed = int(news_config.get("limit_per_feed", 10))
    report_limit = int(news_config.get("report_limit", 10))

    if not args.offline:
        for feed in feeds:
            source = feed["source"]

            try:
                items = collector.fetch_news_feed(
                    source,
                    feed["url"],
                    limit_per_feed,
                    now_ms,
                )
                storage.save_news(items)

            except Exception as error:
                errors.append({
                    "category": "external",
                    "symbol": f"news:{source}",
                    "error": str(error),
                })
                print(
                    f"[ERROR] external news:{source}: {error}",
                    file=sys.stderr,
                )

    announcements = news_config.get("bybit_announcements", {})

    if not args.offline and announcements.get("enabled"):
        source = announcements.get(
            "source", "bybit-announcements"
        )

        try:
            items = collector.fetch_bybit_announcements(
                locale=announcements.get("locale", "en-US"),
                limit=int(announcements.get("limit", limit_per_feed)),
                source=source,
                now_ms=now_ms,
            )
            storage.save_news(items)

        except Exception as error:
            errors.append({
                "category": "external",
                "symbol": f"news:{source}",
                "error": str(error),
            })
            print(
                f"[ERROR] external news:{source}: {error}",
                file=sys.stderr,
            )

    macro_config = config.get("macro", {})

    if not args.offline and macro_config.get("enabled"):
        series_entries = macro_config.get("series", [])
        series_ids = [
            str(entry["id"]).strip()
            for entry in series_entries
            if isinstance(entry, dict) and entry.get("id")
        ]
        categories = {
            str(entry["id"]).strip(): str(
                entry.get("category", "macro")
            )
            for entry in series_entries
            if isinstance(entry, dict) and entry.get("id")
        }

        if series_ids:
            try:
                items = collector.fetch_fred_vintages(
                    series_ids=series_ids,
                    observation_start=macro_config.get(
                        "observation_start", "2015-01-01"
                    ),
                    realtime_start=macro_config.get(
                        "realtime_start", "1776-07-04"
                    ),
                    realtime_end=macro_config.get(
                        "realtime_end", "9999-12-31"
                    ),
                    categories=categories,
                    now_ms=now_ms,
                )
                storage.save_macro_observations(items)

            except Exception as error:
                errors.append({
                    "category": "external",
                    "symbol": "macro:fred",
                    "error": str(error),
                })
                print(
                    f"[ERROR] external macro:fred: {error}",
                    file=sys.stderr,
                )

    currency_config = config.get("currencies", {})
    base = currency_config.get("base")
    quotes = currency_config.get("quotes", [])

    if not args.offline and base and quotes:
        try:
            rates = collector.fetch_currencies(base, quotes)
            storage.save_currency_rates(rates)

        except Exception as error:
            errors.append({
                "category": "external",
                "symbol": f"fx:{base}",
                "error": str(error),
            })
            print(
                f"[ERROR] external fx:{base}: {error}",
                file=sys.stderr,
            )

    index_config = config.get("indices", {})
    index_symbols = index_config.get("symbols", [])

    if not args.offline:
        for symbol in index_symbols:
            try:
                item = collector.fetch_index(symbol, now_ms)
                storage.save_market_indices([item])

            except Exception as error:
                errors.append({
                    "category": "external",
                    "symbol": f"index:{symbol}",
                    "error": str(error),
                })
                print(
                    f"[ERROR] external index:{symbol}: {error}",
                    file=sys.stderr,
                )

    news = storage.load_news(report_limit)

    currencies = []
    if base:
        currencies = [
            item
            for item in storage.load_currency_rates(base)
            if item.quote in quotes
        ]

    indices = [
        item
        for item in storage.load_market_indices()
        if item.symbol in index_symbols
    ]

    return {
        "news": news,
        "currencies": currencies,
        "indices": indices,
    }


def main() -> int:

    parser = argparse.ArgumentParser(
        description="ARGUS CORE — Market Research"
    )

    parser.add_argument(
        "--config",
        default="config/core.json",
    )

    parser.add_argument(
        "--offline",
        action="store_true",
        help="Использовать ранее сохранённые данные",
    )

    parser.add_argument(
        "--no-agents",
        action="store_true",
        help="Не запускать ИИ-агентов",
    )

    parser.add_argument(
        "--testnet-status",
        action="store_true",
        help="Проверить подключение к Bybit testnet (только чтение)",
    )

    parser.add_argument(
        "--testnet-execute",
        action="store_true",
        help="Отправить сигналы на testnet после ручного CONFIRM",
    )

    args = parser.parse_args()

    config = load_config(args.config)
    maintenance = config.get("maintenance", {})
    logger = configure_logging(
        maintenance.get("log_file", "logs/argus.jsonl"),
        max_bytes=int(maintenance.get("log_max_bytes", 1_000_000)),
        backup_count=int(maintenance.get("log_backup_count", 5)),
    )
    log_event(
        logger,
        "run_start",
        mode="offline" if args.offline else "online",
    )

    if args.testnet_status:
        try:
            client = BybitTestnetClient.from_env_file()
            status = testnet_status(client)
            status.update(account_overview(client))
            print(json.dumps(status, ensure_ascii=False, indent=2))
            return 0
        except Exception as error:
            print(f"[ERROR] testnet: {error}", file=sys.stderr)
            return 1

    if args.testnet_execute and args.offline:
        print(
            "[ERROR] Для testnet-исполнения нужен онлайн-запуск",
            file=sys.stderr,
        )
        return 2

    print(f"ARGUS CORE v{__version__}")
    print(f"Профиль: {config['profile']}")
    print(f"Максимальное плечо: {config['max_leverage']}x")
    print("Исполнение реальных ордеров отсутствует.")
    print()

    storage = SQLiteRepository(config["database"])
    collector = BybitCollector()
    external_collector = ExternalCollector()

    results = []
    errors = []

    try:
        for category, symbols in config["markets"].items():
            for symbol in symbols:
                try:
                    candles = collect_candles(
                        args, config, storage, collector, category, symbol
                    )

                    report = analyze(candles)
                    report["features"] = collect_features(
                        args, config, storage, collector,
                        category, symbol, candles,
                    )

                    if category == "linear":
                        report.update(collect_derivatives(
                            args, config, storage, collector, symbol
                        ))

                    results.append(report)

                    line = (
                        f"{category:<7} {symbol:<14} "
                        f"Close: {report['last_close']:<16} "
                        f"Change: {report['change_percent']}% "
                        f"RVOL: {report['relative_volume_20']}"
                    )

                    if category == "linear":
                        line += (
                            f" Funding: {report['funding_rate_last']}"
                            f" OIΔ: {report['open_interest_change_percent']}%"
                        )

                    print(line)

                except Exception as error:
                    errors.append({
                        "category": category,
                        "symbol": symbol,
                        "error": str(error),
                    })

                    print(
                        f"[ERROR] {category} {symbol}: {error}",
                        file=sys.stderr,
                    )

        external = collect_external(
            args, config, storage, external_collector, errors
        )

        now_ms = int(time.time() * 1000)
        retention_days = maintenance.get("stream_retention_days", 30)

        if not args.offline and retention_days > 0:
            try:
                purged = purge_old_stream_data(
                    storage, retention_days, now_ms
                )
                log_event(logger, "retention", **purged)
            except Exception as error:
                errors.append({
                    "category": "maintenance",
                    "symbol": "retention",
                    "error": str(error),
                })
                print(
                    f"[ERROR] retention: {error}", file=sys.stderr
                )

        quality = None

        try:
            quality = build_quality_report(storage, config, now_ms)
        except Exception as error:
            errors.append({
                "category": "quality",
                "symbol": "report",
                "error": str(error),
            })
            print(f"[ERROR] quality report: {error}", file=sys.stderr)

        paper_engine = None
        paper = None

        if config.get("paper", {}).get("enabled", True):
            try:
                paper_engine = PaperEngine(storage, config, now_ms)
                paper_engine.update_positions(now_ms)
            except Exception as error:
                errors.append({
                    "category": "paper",
                    "symbol": "engine",
                    "error": str(error),
                })
                print(f"[ERROR] paper engine: {error}", file=sys.stderr)

        account = (
            paper_engine.account_state(now_ms) if paper_engine else None
        )

        try:
            before_kill = get_kill_switch_state(storage)
            kill_state = evaluate_triggers(
                storage,
                account=account,
                limits=RiskLimits.from_config(config.get("risk", {})),
                now_ms=now_ms,
            )
            if kill_state.active and not before_kill.active:
                notify(
                    storage,
                    config,
                    "kill_switch",
                    f"{kill_state.reason}: {kill_state.triggered_by}",
                    now_ms=now_ms,
                )
        except Exception as error:
            errors.append({
                "category": "kill_switch",
                "symbol": "trigger",
                "error": str(error),
            })
            print(
                f"[ERROR] kill_switch: {error}", file=sys.stderr
            )

        agents = None
        agents_config = config.get("agents", {})

        if agents_config.get("enabled", True) and not args.no_agents:
            try:
                pipeline_config = dict(agents_config)
                pipeline_config["risk"] = config.get("risk", {})
                agents = run_pipeline(
                    results,
                    external,
                    pipeline_config,
                    Decimal(str(config.get("paper_equity", 1000))),
                    account=account,
                    storage=storage,
                    now_ms=now_ms,
                )
            except Exception as error:
                errors.append({
                    "category": "agents",
                    "symbol": "pipeline",
                    "error": str(error),
                })
                print(
                    f"[ERROR] agents pipeline: {error}",
                    file=sys.stderr,
                )

        if paper_engine:
            for signal in (agents or {}).get("signals", []):
                try:
                    paper_engine.register_signal(signal, now_ms)
                except Exception as error:
                    errors.append({
                        "category": "paper",
                        "symbol": signal.get("symbol", "signal"),
                        "error": str(error),
                    })
                    print(
                        f"[ERROR] paper signal: {error}",
                        file=sys.stderr,
                    )

            try:
                paper = paper_engine.report(now_ms)
                write_monthly_reports(
                    config["reports_directory"],
                    paper["trades"],
                    Decimal(paper["initial_equity"]),
                    int(config.get("paper", {}).get(
                        "min_calibration_samples", 10
                    )),
                    now_ms,
                )
            except Exception as error:
                errors.append({
                    "category": "paper",
                    "symbol": "report",
                    "error": str(error),
                })
                print(f"[ERROR] paper report: {error}", file=sys.stderr)

        backtest = None
        backtest_config = config.get("backtest", {})
        backtest_strategy = "trend_rules"

        if backtest_config.get("enabled", True):
            try:
                interval = int(
                    backtest_config.get("interval_minutes", 240)
                )
                history_limit = int(
                    backtest_config.get("history_limit", 500)
                )
                min_history = int(
                    backtest_config.get("min_history", 60)
                )
                candles_by_key = {}

                for category, symbols in config["markets"].items():
                    for symbol in symbols:
                        candles = storage.load(
                            symbol, interval, history_limit, category
                        )

                        if len(candles) >= min_history:
                            candles_by_key[(symbol, category)] = candles

                backtest = run_backtest(
                    candles_by_key,
                    config,
                    Decimal(str(config.get("paper_equity", 1000))),
                )
                try:
                    register_backtest_experiment(
                        storage,
                        candles_by_key,
                        backtest,
                        config,
                        strategy=backtest_strategy,
                    )
                except Exception as error:
                    errors.append({
                        "category": "experiments",
                        "symbol": "register",
                        "error": str(error),
                    })
                    print(
                        f"[ERROR] experiments: {error}", file=sys.stderr
                    )
            except Exception as error:
                errors.append({
                    "category": "backtest",
                    "symbol": "engine",
                    "error": str(error),
                })
                print(f"[ERROR] backtest: {error}", file=sys.stderr)

                try:
                    register_failed_experiment(
                        storage,
                        config,
                        error,
                        strategy=backtest_strategy,
                    )
                except Exception as registry_error:
                    errors.append({
                        "category": "experiments",
                        "symbol": "register_failed",
                        "error": str(registry_error),
                    })

        testnet_executions = []

        if args.testnet_execute:
            try:
                testnet_executions = execute_signals(
                    (agents or {}).get("signals", []),
                    config,
                    storage=storage,
                )
            except Exception as error:
                errors.append({
                    "category": "testnet",
                    "symbol": "execution",
                    "error": str(error),
                })
                print(f"[ERROR] testnet: {error}", file=sys.stderr)

        for item in errors:
            log_event(logger, "error", **item)

        log_event(
            logger,
            "run_end",
            results=len(results),
            errors=len(errors),
            signals=len((agents or {}).get("signals", [])),
        )

    finally:
        storage.close()

    json_file, md_file = export_report(
        results,
        errors,
        config["reports_directory"],
        external=external,
        agents=agents,
        paper=paper,
        backtest=backtest,
        testnet_executions=testnet_executions,
        quality=quality,
    )

    print()
    print(f"Новости: {len(external['news'])}")
    print(f"Курсы валют: {len(external['currencies'])}")
    print(f"Индексы: {len(external['indices'])}")
    print(f"Сигналы ИИ: {len((agents or {}).get('signals', []))}")
    if quality:
        print(
            "Качество: "
            f"пропусков {len(quality['gaps'])}, "
            f"выбросов {len(quality['outliers'])}, "
            f"устаревших {len(quality['stale'])}, "
            f"новостей {quality['news']['articles']} "
            f"в {quality['news']['clusters']} кластерах"
        )
    if paper:
        account_info = paper["account"]
        print(
            f"Paper: капитал {account_info['equity']}, "
            f"сделок {paper['summary']['trades']}, "
            f"открыто {account_info['open_positions']}, "
            f"ожидает {account_info['pending_orders']}"
        )
    if backtest:
        summary = backtest["summary"]
        print(
            f"Бэктест: сделок {summary['trades']}, "
            f"win rate {summary['win_rate_percent']}%, "
            f"PnL {summary['net_pnl']}"
        )
    if testnet_executions:
        for item in testnet_executions:
            print(
                f"Testnet {item.get('symbol')}: {item.get('status')}"
            )
    print(f"JSON: {json_file}")
    print(f"Markdown: {md_file}")
    print(f"Успешно: {len(results)}")
    print(f"Ошибки: {len(errors)}")

    return 0 if results and not errors else 1


if __name__ == "__main__":
    raise SystemExit(main())
