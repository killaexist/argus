"""Версионированные миграции схемы SQLite из каталога `migrations/`."""

import sqlite3
import time

from pathlib import Path


MIGRATIONS_DIR = Path(__file__).resolve().parent.parent / "migrations"
MIGRATIONS_TABLE = """
    CREATE TABLE IF NOT EXISTS schema_migrations (
        version TEXT PRIMARY KEY,
        applied_at_ms INTEGER NOT NULL
    )
"""


def split_statements(script: str) -> list[str]:
    statements = []
    buffer = ""

    for line in script.splitlines(keepends=True):
        buffer += line

        if sqlite3.complete_statement(buffer):
            statement = buffer.strip()

            if statement:
                statements.append(statement)

            buffer = ""

    leftover = buffer.strip()

    if leftover and not all(
        line.strip().startswith("--") or not line.strip()
        for line in leftover.splitlines()
    ):
        raise ValueError("Незавершённый SQL-оператор в миграции")

    return statements


def applied_versions(connection: sqlite3.Connection) -> set[str]:
    connection.execute(MIGRATIONS_TABLE)
    return {
        row[0]
        for row in connection.execute("SELECT version FROM schema_migrations")
    }


def migration_files(directory: Path) -> list[Path]:
    if not directory.is_dir():
        raise FileNotFoundError(f"Каталог миграций не найден: {directory}")

    return sorted(
        path for path in directory.glob("*.sql") if path.is_file()
    )


def apply_migrations(
    connection: sqlite3.Connection,
    directory: str | Path | None = None,
) -> list[str]:
    folder = Path(directory) if directory is not None else MIGRATIONS_DIR
    applied = applied_versions(connection)
    applied_now = []

    for path in migration_files(folder):
        version = path.stem

        if version in applied:
            continue

        script = path.read_text(encoding="utf-8")
        statements = split_statements(script)

        connection.execute("BEGIN")

        try:
            for statement in statements:
                connection.execute(statement)

            connection.execute(
                "INSERT INTO schema_migrations (version, applied_at_ms) "
                "VALUES (?, ?)",
                (version, int(time.time() * 1000)),
            )
        except Exception:
            connection.rollback()
            raise

        connection.commit()
        applied.add(version)
        applied_now.append(version)

    connection.commit()
    return applied_now
