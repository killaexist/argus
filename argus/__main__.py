"""Точка входа ARGUS CORE."""

import argparse
import json
import sys

from pathlib import Path

from . import __version__
from .analytics import analyze
from .bybit import BybitCollector
from .reports import export_report
from .storage import SQLiteRepository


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

    config = json.loads(
        Path(args.config).read_text(encoding="utf-8")
    )

    if (
        config["trading_mode"] != "paper"
        or config["live_execution"] is not False
        or config["leverage"] is not False
        or config["market"] != "spot"
    ):
        raise RuntimeError(
            "Эта версия поддерживает только исследование спота"
        )

    print(f"ARGUS CORE v{__version__}")
    print(f"Профиль: {config['profile']}")
    print("Исполнение реальных ордеров отсутствует.")
    print()

    storage = SQLiteRepository(config["database"])
    collector = BybitCollector()

    results = []
    errors = []

    interval = int(config["interval_minutes"])
    limit = int(config["candle_limit"])

    if not 21 <= limit <= 999:
        storage.close()
        raise ValueError("candle_limit должен быть между 21 и 999")

    try:
        for symbol in config["symbols"]:
            try:
                if args.offline:
                    candles = storage.load(
                        symbol,
                        interval,
                        limit,
                    )
                else:
                    candles = collector.fetch(
                        symbol,
                        interval,
                        limit,
                    )

                    if not candles:
                        raise RuntimeError(
                            "Нет закрытых свечей"
                        )

                    storage.save(candles)

                report = analyze(candles)

                results.append(report)

                print(
                    f"{symbol:<14} "
                    f"Close: {report['last_close']:<16} "
                    f"Change: {report['change_percent']}% "
                    f"RVOL: {report['relative_volume_20']}"
                )

            except Exception as error:
                errors.append({
                    "symbol": symbol,
                    "error": str(error),
                })

                print(
                    f"[ERROR] {symbol}: {error}",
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
