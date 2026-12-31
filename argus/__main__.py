"""Точка входа ARGUS CORE."""

import argparse
import sys

from . import __version__
from .analytics import analyze, analyze_derivatives
from .bybit import BybitCollector
from .config import load_config
from .reports import export_report
from .storage import SQLiteRepository


def collect_candles(args, config, storage, collector, category, symbol):
    interval = int(config["interval_minutes"])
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

    args = parser.parse_args()

    config = load_config(args.config)

    print(f"ARGUS CORE v{__version__}")
    print(f"Профиль: {config['profile']}")
    print(f"Максимальное плечо: {config['max_leverage']}x")
    print("Исполнение реальных ордеров отсутствует.")
    print()

    storage = SQLiteRepository(config["database"])
    collector = BybitCollector()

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

    finally:
        storage.close()

    json_file, md_file = export_report(
        results,
        errors,
        config["reports_directory"],
    )

    print()
    print(f"JSON: {json_file}")
    print(f"Markdown: {md_file}")
    print(f"Успешно: {len(results)}")
    print(f"Ошибки: {len(errors)}")

    return 0 if results and not errors else 1


if __name__ == "__main__":
    raise SystemExit(main())
