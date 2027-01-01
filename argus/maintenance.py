"""CLI обслуживания: health, backup, restore, retention, archive."""

import argparse
import json

from .archive import export_history_archive
from .backup import backup_database, restore_backup
from .config import load_config
from .health import run_health_check
from .kill_switch import get_state, reset, trigger
from .quality import build_acceptance_report
from .retention import purge_old_stream_data
from .storage import SQLiteRepository


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="ARGUS CORE — обслуживание и проверки"
    )
    parser.add_argument("--config", default="config/core.json")
    commands = parser.add_subparsers(dest="command", required=True)

    commands.add_parser("health", help="Проверить БД, диск и качество")
    commands.add_parser("backup", help="Сделать и проверить бэкап БД")
    restore = commands.add_parser("restore", help="Восстановить БД из копии")
    restore.add_argument("source")
    restore.add_argument("target")
    commands.add_parser(
        "retention", help="Удалить устаревшие сделки/стакан/тикеры"
    )
    commands.add_parser("archive", help="Выгрузить историю в Parquet")
    acceptance = commands.add_parser(
        "acceptance", help="Проверить 72-часовую приёмку этапа 1"
    )
    acceptance.add_argument("--hours", type=float, default=72.0)
    kill = commands.add_parser(
        "kill-switch", help="Статус и управление kill switch"
    )
    kill.add_argument(
        "--action", choices=("status", "enable", "disable"),
        default="status",
    )
    kill.add_argument("--reason", default="manual")
    kill.add_argument("--actor", default="owner")
    kill.add_argument("--confirm", default="")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    config = load_config(args.config)
    maintenance = config.get("maintenance", {})
    database = config.get("database", "data/argus.sqlite3")

    if args.command == "restore":
        result = restore_backup(args.source, args.target)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if result.get("ok") else 1

    if args.command == "backup":
        result = backup_database(
            database,
            maintenance.get("backup_directory", "backups"),
            keep=int(maintenance.get("backup_keep", 7)),
        )
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if result.get("ok") else 1

    storage = SQLiteRepository(database)

    try:
        if args.command == "health":
            result = run_health_check(
                storage, config, db_path=database
            )
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0 if result["status"] == "ok" else 1

        if args.command == "retention":
            result = purge_old_stream_data(
                storage,
                maintenance.get("stream_retention_days", 30),
            )
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0

        if args.command == "archive":
            result = export_history_archive(
                storage,
                maintenance.get(
                    "archive_directory", "data/archive"
                ),
            )
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0

        if args.command == "acceptance":
            result = build_acceptance_report(
                storage, config, hours=args.hours
            )
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0 if result["ok"] else 1

        if args.command == "kill-switch":
            try:
                if args.action == "enable":
                    state = trigger(storage, args.reason, args.actor)
                elif args.action == "disable":
                    state = reset(
                        storage, args.actor, args.confirm
                    )
                else:
                    state = get_state(storage)
                result = state.to_dict()
                result["ok"] = True
                print(json.dumps(result, ensure_ascii=False, indent=2))
                return 0
            except ValueError as error:
                print(json.dumps(
                    {"ok": False, "error": str(error)},
                    ensure_ascii=False, indent=2,
                ))
                return 1

    finally:
        storage.close()

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
