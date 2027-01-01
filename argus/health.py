"""Health-check базы, диска, качества данных и бэкапов."""

import shutil
import time

from pathlib import Path

from .quality import build_quality_report


def _backup_info(directory: str) -> dict:
    folder = Path(directory)
    backups = sorted(folder.glob("argus_*.sqlite3"))
    latest = backups[-1] if backups else None
    return {
        "directory": str(folder),
        "exists": folder.exists(),
        "count": len(backups),
        "latest": latest.name if latest else None,
        "latest_size_bytes": latest.stat().st_size if latest else None,
    }


def run_health_check(
    storage,
    config: dict,
    now_ms: int | None = None,
    db_path: str | Path | None = None,
    check_quality: bool = True,
) -> dict:
    moment = now_ms if now_ms is not None else int(time.time() * 1000)
    maintenance = config.get("maintenance", {})
    min_free_mb = float(maintenance.get("min_free_mb", 100))
    database_path = Path(
        db_path or config.get("database", "data/argus.sqlite3")
    )

    try:
        quick = storage.connection.execute(
            "PRAGMA quick_check"
        ).fetchone()[0]
        database = {
            "ok": quick == "ok",
            "path": str(database_path),
            "quick_check": quick,
            "size_bytes": (
                database_path.stat().st_size
                if database_path.exists() else None
            ),
        }
    except Exception as error:
        database = {
            "ok": False,
            "path": str(database_path),
            "error": str(error),
        }

    disk_root = database_path.parent if database_path.parent.exists() else Path(".")
    usage = shutil.disk_usage(disk_root)
    free_mb = round(usage.free / (1024 * 1024), 2)
    disk = {
        "ok": free_mb >= min_free_mb,
        "path": str(disk_root),
        "free_mb": free_mb,
        "threshold_mb": min_free_mb,
        "total_mb": round(usage.total / (1024 * 1024), 2),
    }
    quality_summary = None
    quality_error = None

    if check_quality:
        try:
            report = build_quality_report(storage, config, moment)
            quality_summary = {
                "gaps": len(report["gaps"]),
                "outliers": len(report["outliers"]),
                "stale": len(report["stale"]),
                "news_articles": report["news"]["articles"],
                "news_clusters": report["news"]["clusters"],
            }
        except Exception as error:
            quality_error = str(error)

    backups = _backup_info(
        maintenance.get("backup_directory", "backups")
    )
    status = "ok"

    if not database["ok"] or not disk["ok"]:
        status = "error"
    elif quality_error or (
        quality_summary
        and (
            quality_summary["gaps"]
            or quality_summary["outliers"]
            or quality_summary["stale"]
        )
    ):
        status = "degraded"

    return {
        "status": status,
        "timestamp_ms": moment,
        "database": database,
        "disk": disk,
        "quality": quality_summary,
        "quality_error": quality_error,
        "backups": backups,
    }
