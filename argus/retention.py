"""Настраиваемый срок хранения сырых потоковых данных."""

import time


STREAM_TABLES = ("trades", "orderbook_events", "tickers")


def purge_old_stream_data(
    storage,
    retention_days: int | float,
    now_ms: int | None = None,
) -> dict:
    if retention_days < 0:
        raise ValueError("Срок хранения не может быть отрицательным")

    moment = now_ms if now_ms is not None else int(time.time() * 1000)
    cutoff_ms = moment - int(float(retention_days) * 86_400_000)
    deleted = {}

    if retention_days > 0:
        with storage.connection:
            for table in STREAM_TABLES:
                cursor = storage.connection.execute(
                    f'DELETE FROM "{table}" WHERE timestamp_ms < ?',
                    (cutoff_ms,),
                )
                deleted[table] = cursor.rowcount
    else:
        deleted = {table: 0 for table in STREAM_TABLES}

    return {
        "retention_days": retention_days,
        "cutoff_ms": cutoff_ms,
        "deleted": deleted,
        "total_deleted": sum(deleted.values()),
    }
