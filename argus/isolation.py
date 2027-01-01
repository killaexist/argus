"""Изоляция дочерних процессов от секретов и файлов проекта (SAFE-02, SAFE-06)."""

import os
import re

from collections.abc import Mapping


AGENT_ENV_NAMES = frozenset({
    "PATH", "HOME", "USER", "LOGNAME", "SHELL", "LANG", "LANGUAGE", "TERM",
    "TZ", "TMPDIR", "SSL_CERT_FILE", "SSL_CERT_DIR", "NODE_EXTRA_CA_CERTS",
    "HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY", "ALL_PROXY",
    "http_proxy", "https_proxy", "no_proxy", "all_proxy",
})
AGENT_ENV_PREFIXES = ("LC_", "XDG_")
SECRET_PATTERN = re.compile(
    r"(^BYBIT_|KEY|SECRET|TOKEN|PASSWORD|PASSWD|CREDENTIAL|PRIVATE|AUTH)",
    re.IGNORECASE,
)


def agent_environment(source: Mapping[str, str] | None = None) -> dict[str, str]:
    """Только то, что нужно CLI агента для запуска и сети; без секретов."""

    source = os.environ if source is None else source

    return {
        name: value
        for name, value in source.items()
        if (name in AGENT_ENV_NAMES or name.startswith(AGENT_ENV_PREFIXES))
        and not SECRET_PATTERN.search(name)
    }


def without_secrets(source: Mapping[str, str] | None = None) -> dict[str, str]:
    """Окружение процесса без переменных, похожих на секреты."""

    source = os.environ if source is None else source

    return {
        name: value
        for name, value in source.items()
        if not SECRET_PATTERN.search(name)
    }
