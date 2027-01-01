"""Структурированные JSON-логи с маскировкой секретов."""

import json
import logging
import re

from datetime import UTC, datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path


SENSITIVE_KEYS = (
    "api_key", "apikey", "api_secret", "secret", "token",
    "password", "passwd", "authorization", "cookie",
)
_STANDARD_ATTRS = {
    "name", "msg", "args", "levelname", "levelno", "pathname",
    "filename", "module", "exc_info", "exc_text", "stack_info",
    "lineno", "funcName", "created", "msecs", "relativeCreated",
    "thread", "threadName", "processName", "process", "message",
    "asctime", "event",
}
_HEADER_PATTERN = re.compile(
    r"(?im)^(\s*(?:authorization|cookie)\s*[:=]\s*).+$"
)
_KV_PATTERN = re.compile(
    r"(?i)((?:fred_)?api[_-]?key|api[_-]?secret|secret|token|password|"
    r"passwd)\s*([:=])\s*([^\s,;\"']+)"
)
_BEARER_PATTERN = re.compile(r"(?i)\bbearer\s+([A-Za-z0-9._\-]+)")


def mask_secrets(text: object) -> str:
    value = str(text)
    value = _HEADER_PATTERN.sub(r"\1***", value)
    value = _KV_PATTERN.sub(r"\1\2***", value)
    value = _BEARER_PATTERN.sub("Bearer ***", value)
    return value


def _sanitize(value: object) -> object:
    if isinstance(value, dict):
        result: dict[str, object] = {}
        for key, item in value.items():
            lowered = str(key).lower()
            if any(part in lowered for part in SENSITIVE_KEYS):
                result[str(key)] = "***"
            else:
                result[str(key)] = _sanitize(item)
        return result

    if isinstance(value, (list, tuple)):
        return [_sanitize(item) for item in value]

    if isinstance(value, str):
        return mask_secrets(value)

    return value


class JsonFormatter(logging.Formatter):

    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "timestamp": datetime.fromtimestamp(
                record.created, tz=UTC
            ).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "event": getattr(record, "event", record.getMessage()),
            "message": mask_secrets(record.getMessage()),
        }

        for key, value in record.__dict__.items():
            if key in _STANDARD_ATTRS or key.startswith("_"):
                continue
            lowered = key.lower()

            if any(part in lowered for part in SENSITIVE_KEYS):
                payload[key] = "***"
            else:
                payload[key] = _sanitize(value)

        return json.dumps(payload, ensure_ascii=False, default=str)


def configure_logging(
    path: str | Path = "logs/argus.jsonl",
    level: str = "INFO",
    max_bytes: int = 1_000_000,
    backup_count: int = 5,
) -> logging.Logger:
    file = Path(path)
    file.parent.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger("argus")
    logger.setLevel(getattr(logging, str(level).upper(), logging.INFO))
    logger.propagate = False

    for handler in list(logger.handlers):
        logger.removeHandler(handler)
        handler.close()

    handler = RotatingFileHandler(
        file,
        maxBytes=max_bytes,
        backupCount=backup_count,
        encoding="utf-8",
    )
    handler.setFormatter(JsonFormatter())
    logger.addHandler(handler)
    return logger


def log_event(
    logger: logging.Logger, event: str, **fields: object
) -> None:
    logger.info(event, extra={"event": event, **fields})
