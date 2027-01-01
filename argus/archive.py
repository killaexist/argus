"""Экспорт истории SQLite в Parquet-архив (опциональный pyarrow)."""

from pathlib import Path


ARCHIVE_TABLES = (
    "candles",
    "funding_rates",
    "open_interest",
    "news",
    "macro_vintages",
    "trades",
    "orderbook_events",
    "tickers",
    "currency_rates",
    "market_indices",
)


def pyarrow_available() -> bool:
    try:
        import pyarrow  # noqa: F401
        import pyarrow.parquet  # noqa: F401
    except ImportError:
        return False

    return True


def _import_pyarrow():
    try:
        import pyarrow as pa
        import pyarrow.parquet as pq
    except ImportError as error:
        raise RuntimeError(
            "Parquet-архив требует pyarrow: pip install -e '.[archive]'"
        ) from error

    return pa, pq


def _infer_schema(pa, names: list[str], rows: list[tuple]):
    fields = []

    for index, name in enumerate(names):
        values = [
            row[index] for row in rows
            if row[index] is not None
        ]

        if not values:
            arrow_type = pa.string()
        elif all(
            isinstance(value, int) and not isinstance(value, bool)
            for value in values
        ):
            arrow_type = pa.int64()
        elif all(
            isinstance(value, (int, float))
            and not isinstance(value, bool)
            for value in values
        ):
            arrow_type = pa.float64()
        else:
            arrow_type = pa.string()

        fields.append((name, arrow_type))

    return pa.schema(fields)


def _convert_batch(pa, names, schema, rows, schema_types):
    columns = {}

    for index, name in enumerate(names):
        kind = schema_types[index]

        if kind == "int":
            values = [
                None if row[index] is None else int(row[index])
                for row in rows
            ]
        elif kind == "float":
            values = [
                None if row[index] is None else float(row[index])
                for row in rows
            ]
        else:
            values = [
                None if row[index] is None else str(row[index])
                for row in rows
            ]

        columns[name] = pa.array(values, type=schema.field(name).type)

    return pa.table(columns, schema=schema)


def export_history_archive(
    storage,
    directory: str | Path,
    tables: list[str] | tuple[str, ...] | None = None,
    batch_size: int = 5000,
) -> dict:
    if batch_size <= 0:
        raise ValueError("Размер пакета должен быть положительным")

    pa, pq = _import_pyarrow()
    folder = Path(directory)
    folder.mkdir(parents=True, exist_ok=True)
    existing = {
        row[0]
        for row in storage.connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        )
    }
    requested = list(tables) if tables is not None else list(ARCHIVE_TABLES)
    files = {}
    total_rows = 0

    for table in requested:
        if table not in ARCHIVE_TABLES:
            raise ValueError(f"Таблица не входит в архив: {table}")

        if table not in existing:
            continue

        cursor = storage.connection.execute(f'SELECT * FROM "{table}"')
        names = [column[0] for column in cursor.description]
        first_rows = cursor.fetchmany(batch_size)

        if not first_rows:
            schema = pa.schema([(name, pa.string()) for name in names])
            schema_types = ["str"] * len(names)
            path = folder / f"{table}.parquet"
            writer = pq.ParquetWriter(path, schema)
            writer.write_table(
                pa.table(
                    {
                        name: pa.array([], type=pa.string())
                        for name in names
                    },
                    schema=schema,
                )
            )
            writer.close()
            files[table] = {"path": str(path), "rows": 0}
            continue

        schema = _infer_schema(pa, names, first_rows)
        schema_types = []
        for name in names:
            arrow_type = schema.field(name).type

            if pa.types.is_integer(arrow_type):
                schema_types.append("int")
            elif pa.types.is_floating(arrow_type):
                schema_types.append("float")
            elif pa.types.is_string(arrow_type):
                schema_types.append("str")
            else:
                schema_types.append("str")

        path = folder / f"{table}.parquet"
        writer = pq.ParquetWriter(path, schema)
        count = 0
        rows = first_rows

        while rows:
            table_data = _convert_batch(
                pa, names, schema, rows, schema_types
            )
            writer.write_table(table_data)
            count += len(rows)
            rows = cursor.fetchmany(batch_size)

        writer.close()
        files[table] = {"path": str(path), "rows": count}
        total_rows += count

    return {
        "directory": str(folder),
        "files": files,
        "tables": list(files),
        "rows": total_rows,
    }
