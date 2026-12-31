"""Точка входа ARGUS CORE."""

import argparse
import sys
import time

from . import __version__
from .agents import run_pipeline
from .analytics import analyze, analyze_derivatives
from .bybit import BybitCollector
from .config import load_config
from .external import ExternalCollector
from .indicators import build_features
from .reports import export_report
from .storage import SQLiteRepository
from decimal import Decimal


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
        str(config["interval_minutes"]): build_features(base_candles)
    }

    for interval in config.get("timeframes", []):
        candles = collect_candles(
            args, config, storage, collector, category, symbol, interval
        )
        features[str(interval)] = build_features(candles)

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

    args = parser.parse_args()

    config = load_config(args.config)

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

    finally:
        storage.close()

    json_file, md_file = export_report(
        results,
        errors,
        config["reports_directory"],
        external=external,
        agents=agents,
    )

    print()
    print(f"Новости: {len(external['news'])}")
    print(f"Курсы валют: {len(external['currencies'])}")
    print(f"Индексы: {len(external['indices'])}")
    print(f"Сигналы ИИ: {len((agents or {}).get('signals', []))}")
    print(f"JSON: {json_file}")
    print(f"Markdown: {md_file}")
    print(f"Успешно: {len(results)}")
    print(f"Ошибки: {len(errors)}")

    return 0 if results and not errors else 1


if __name__ == "__main__":
    raise SystemExit(main())
