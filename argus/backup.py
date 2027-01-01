"""Резервное копирование SQLite и проверка восстановления."""

import sqlite3

from datetime import UTC, datetime
from pathlib import Path


def _connection_uri(path: Path) -> str:
    return f"file:{path.as_posix()}?mode=ro"


def verify_backup(path: str | Path) -> dict:
    file = Path(path)

    if not file.exists():
        return {"ok": False, "path": str(file), "error": "not_found"}

    connection = sqlite3.connect(_connection_uri(file), uri=True)

    try:
        integrity = connection.execute(
            "PRAGMA integrity_check"
        ).fetchone()[0]
        quick = connection.execute("PRAGMA quick_check").fetchone()[0]
        tables = [
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' "
                "AND name NOT LIKE 'sqlite_%' ORDER BY name"
            )
        ]
        migrations = []

        if "schema_migrations" in tables:
            migrations = [
                row[0]
                for row in connection.execute(
                    "SELECT version FROM schema_migrations ORDER BY version"
                )
            ]
    finally:
        connection.close()

    ok = integrity == "ok" and quick == "ok"
    return {
        "ok": ok,
        "path": str(file),
        "integrity": integrity,
        "quick_check": quick,
        "tables": tables,
        "migrations": migrations,
    }


def restore_backup(
    backup_path: str | Path, target_path: str | Path
) -> dict:
    source = Path(backup_path)
    target = Path(target_path)

    if not source.exists():
        raise FileNotFoundError(f"Нет резервной копии: {source}")

    if source.resolve() == target.resolve():
        raise ValueError("Цель восстановления совпадает с копией")

    target.parent.mkdir(parents=True, exist_ok=True)
    source_connection = sqlite3.connect(source)
    target_connection = sqlite3.connect(target)

    try:
        source_connection.backup(target_connection)
    finally:
        target_connection.close()
        source_connection.close()

    result = verify_backup(target)
    result["path"] = str(target)
    return result


def backup_database(
    db_path: str | Path,
    backup_dir: str | Path,
    now_ms: int | None = None,
    keep: int = 7,
    verify_restore: bool = True,
) -> dict:
    source = Path(db_path)

    if not source.exists():
        raise FileNotFoundError(f"Нет базы данных: {source}")

    folder = Path(backup_dir)
    folder.mkdir(parents=True, exist_ok=True)
    moment = (
        datetime.fromtimestamp(now_ms / 1000, tz=UTC)
        if now_ms is not None
        else datetime.now(UTC)
    )
    stamp = moment.strftime("%Y%m%dT%H%M%S%fZ")
    target = folder / f"argus_{stamp}.sqlite3"

    source_connection = sqlite3.connect(source)
    target_connection = sqlite3.connect(target)

    try:
        source_connection.backup(target_connection)
    finally:
        target_connection.close()
        source_connection.close()

    result = verify_backup(target)
    result["path"] = str(target)
    result["size_bytes"] = target.stat().st_size
    result["created_at_ms"] = int(moment.timestamp() * 1000)

    if verify_restore:
        restore_target = folder / ".restore-check.sqlite3"
        restore_target.unlink(missing_ok=True)

        for suffix in ("-wal", "-shm"):
            Path(str(restore_target) + suffix).unlink(missing_ok=True)

        restored = restore_backup(target, restore_target)
        result["restore_ok"] = bool(restored.get("ok"))

        restore_target.unlink(missing_ok=True)

        for suffix in ("-wal", "-shm"):
            Path(str(restore_target) + suffix).unlink(missing_ok=True)

        result["ok"] = bool(result.get("ok")) and result["restore_ok"]

    pruned = []

    if keep > 0:
        backups = sorted(folder.glob("argus_*.sqlite3"))

        for stale in backups[:-keep]:
            if stale.resolve() == target.resolve():
                continue

            stale.unlink(missing_ok=True)
            pruned.append(str(stale))

    result["pruned"] = pruned
    return result
