"""Вход в веб-интерфейс по паролю: хэш scrypt, cookie-сессии, защита от перебора.

Пароль задаётся командой:

    python3 -m argus.auth set-password
"""

import argparse
import base64
import getpass
import hashlib
import hmac
import json
import os
import secrets
import sys
import threading
import time

from http.cookies import CookieError, SimpleCookie
from pathlib import Path


DEFAULT_PATH = "data/web_auth.json"
COOKIE_NAME = "argus_session"
SCRYPT_N = 2 ** 15
SCRYPT_R = 8
SCRYPT_P = 1
SCRYPT_MAXMEM = 64 * 1024 * 1024
MIN_PASSWORD_LENGTH = 10
USERNAME_PATTERN = set("abcdefghijklmnopqrstuvwxyz0123456789._-")


class AuthError(Exception):

    def __init__(self, message: str, retry_after: int = 0):
        super().__init__(message)
        self.retry_after = retry_after


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def _scrypt(password: str, salt: bytes, n: int, r: int, p: int) -> bytes:
    return hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=n,
        r=r,
        p=p,
        maxmem=SCRYPT_MAXMEM,
        dklen=32,
    )


def hash_password(password: str, n: int = SCRYPT_N) -> dict:
    salt = secrets.token_bytes(16)
    return {
        "algorithm": "scrypt",
        "n": n,
        "r": SCRYPT_R,
        "p": SCRYPT_P,
        "salt": _b64(salt),
        "hash": _b64(_scrypt(password, salt, n, SCRYPT_R, SCRYPT_P)),
    }


def verify_password(record: dict, password: str) -> bool:
    try:
        expected = base64.b64decode(record["hash"])
        actual = _scrypt(
            password,
            base64.b64decode(record["salt"]),
            int(record["n"]),
            int(record["r"]),
            int(record["p"]),
        )
    except (KeyError, TypeError, ValueError):
        return False

    return hmac.compare_digest(actual, expected)


def validate_username(username: str) -> str:
    if (
        not isinstance(username, str)
        or not 1 <= len(username) <= 32
        or set(username) - USERNAME_PATTERN
    ):
        raise ValueError("Имя: 1–32 символа a-z, 0-9, точка, дефис, подчёркивание")

    return username


def save_credentials(path: str, username: str, password: str) -> None:
    validate_username(username)

    if len(password) < MIN_PASSWORD_LENGTH:
        raise ValueError(
            f"Пароль должен быть не короче {MIN_PASSWORD_LENGTH} символов"
        )

    file = Path(path)
    file.parent.mkdir(parents=True, exist_ok=True)
    temporary = file.with_name(f".{file.name}.tmp")
    descriptor = os.open(
        temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600
    )

    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        json.dump({
            "username": username,
            "password": hash_password(password),
            "updated_at": int(time.time()),
        }, handle)

    os.chmod(temporary, 0o600)
    os.replace(temporary, file)


def load_credentials(path: str) -> dict | None:
    file = Path(path)

    if not file.exists():
        return None

    data = json.loads(file.read_text(encoding="utf-8"))

    if not isinstance(data, dict) or "username" not in data or "password" not in data:
        raise ValueError(f"Повреждён файл учётных данных {path}")

    return data


class LoginGuard:
    """Блокирует перебор: после N неудач с адреса — пауза."""

    def __init__(
        self,
        max_failures: int = 5,
        window_seconds: int = 900,
        lock_seconds: int = 900,
        global_max_failures: int = 50,
        clock=time.monotonic,
    ):
        self.max_failures = max_failures
        self.window = window_seconds
        self.lock = lock_seconds
        self.global_max = global_max_failures
        self.clock = clock
        self._failures: dict[str, list[float]] = {}
        self._locked: dict[str, float] = {}
        self._global: list[float] = []
        self._mutex = threading.Lock()

    def _prune(self, now: float) -> None:
        self._global = [t for t in self._global if now - t < self.window]

        for key in list(self._failures):
            self._failures[key] = [
                t for t in self._failures[key] if now - t < self.window
            ]

            if not self._failures[key]:
                del self._failures[key]

        for key, until in list(self._locked.items()):
            if until <= now:
                del self._locked[key]

    def check(self, key: str) -> None:
        with self._mutex:
            now = self.clock()
            self._prune(now)
            until = max(
                self._locked.get(key, 0),
                self._locked.get("*", 0),
            )

            if until > now:
                raise AuthError(
                    "Слишком много неудачных попыток, попробуйте позже",
                    int(until - now) + 1,
                )

    def failure(self, key: str) -> None:
        with self._mutex:
            now = self.clock()
            failures = self._failures.setdefault(key, [])
            failures.append(now)
            self._global.append(now)

            if len(failures) >= self.max_failures:
                self._locked[key] = now + self.lock
                failures.clear()

            if len(self._global) >= self.global_max:
                self._locked["*"] = now + self.lock
                self._global.clear()

    def success(self, key: str) -> None:
        with self._mutex:
            self._failures.pop(key, None)


class SessionStore:

    def __init__(
        self,
        lifetime_seconds: int = 12 * 3600,
        idle_seconds: int = 2 * 3600,
        clock=time.monotonic,
    ):
        self.lifetime = lifetime_seconds
        self.idle = idle_seconds
        self.clock = clock
        self._sessions: dict[str, dict] = {}
        self._mutex = threading.Lock()

    @staticmethod
    def _key(token: str) -> str:
        return hashlib.sha256(token.encode("utf-8")).hexdigest()

    def create(self, username: str) -> tuple[str, dict]:
        token = secrets.token_urlsafe(32)
        now = self.clock()
        session = {
            "username": username,
            "csrf_token": secrets.token_urlsafe(32),
            "created": now,
            "seen": now,
        }

        with self._mutex:
            for key, item in list(self._sessions.items()):
                if self._expired(item, now):
                    del self._sessions[key]

            self._sessions[self._key(token)] = session

        return token, dict(session)

    def _expired(self, session: dict, now: float) -> bool:
        return (
            now - session["created"] >= self.lifetime
            or now - session["seen"] >= self.idle
        )

    def get(self, token: str | None) -> dict | None:
        if not token:
            return None

        with self._mutex:
            key = self._key(token)
            session = self._sessions.get(key)

            if session is None:
                return None

            now = self.clock()

            if self._expired(session, now):
                del self._sessions[key]
                return None

            session["seen"] = now
            return dict(session)

    def revoke(self, token: str | None) -> None:
        if token:
            with self._mutex:
                self._sessions.pop(self._key(token), None)


class Authenticator:

    def __init__(
        self,
        credentials: dict | None,
        guard: LoginGuard | None = None,
        sessions: SessionStore | None = None,
    ):
        self.credentials = credentials
        self.guard = guard or LoginGuard()
        self.sessions = sessions or SessionStore()
        self._dummy = hash_password(secrets.token_urlsafe(16))

    @classmethod
    def from_file(cls, path: str = DEFAULT_PATH) -> "Authenticator":
        return cls(load_credentials(path))

    @property
    def enabled(self) -> bool:
        return self.credentials is not None

    def login(self, username, password, client: str) -> tuple[str, dict]:
        self.guard.check(client)

        if self.credentials is None:
            raise AuthError("Вход по паролю не настроен")

        if not isinstance(username, str) or not isinstance(password, str):
            username, password = "", ""

        expected_user = self.credentials["username"]
        user_ok = hmac.compare_digest(
            username.encode("utf-8"), expected_user.encode("utf-8")
        )
        record = self.credentials["password"] if user_ok else self._dummy
        password_ok = verify_password(record, password[:1024])

        if not (user_ok and password_ok):
            self.guard.failure(client)
            raise AuthError("Неверное имя или пароль")

        self.guard.success(client)
        return self.sessions.create(expected_user)

    @staticmethod
    def token_from(cookie_header: str | None) -> str | None:
        if not cookie_header:
            return None

        cookie = SimpleCookie()

        try:
            cookie.load(cookie_header)
        except CookieError:
            return None

        morsel = cookie.get(COOKIE_NAME)
        return morsel.value if morsel else None

    def session(self, cookie_header: str | None) -> dict | None:
        return self.sessions.get(self.token_from(cookie_header))

    def logout(self, cookie_header: str | None) -> None:
        self.sessions.revoke(self.token_from(cookie_header))

    def cookie(self, token: str, secure: bool) -> str:
        return self._cookie(token, secure, self.sessions.lifetime)

    def clear_cookie(self, secure: bool) -> str:
        return self._cookie("", secure, 0)

    @staticmethod
    def _cookie(value: str, secure: bool, max_age: int) -> str:
        parts = [
            f"{COOKIE_NAME}={value}",
            "Path=/",
            "HttpOnly",
            "SameSite=Strict",
            f"Max-Age={max_age}",
        ]

        if secure:
            parts.append("Secure")

        return "; ".join(parts)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="ARGUS CORE — вход в веб")
    parser.add_argument("--file", default=DEFAULT_PATH)
    commands = parser.add_subparsers(dest="command", required=True)
    setter = commands.add_parser("set-password", help="задать имя и пароль")
    setter.add_argument("--user", default="argus")
    commands.add_parser("status", help="показать, включён ли вход")
    commands.add_parser("remove", help="удалить учётные данные")
    args = parser.parse_args(argv)

    if args.command == "set-password":
        try:
            validate_username(args.user)
        except ValueError as error:
            parser.error(str(error))

        password = getpass.getpass("Новый пароль: ")

        if password != getpass.getpass("Повторите пароль: "):
            print("Пароли не совпадают", file=sys.stderr)
            return 1

        try:
            save_credentials(args.file, args.user, password)
        except ValueError as error:
            print(error, file=sys.stderr)
            return 1

        print(f"Пароль для «{args.user}» сохранён в {args.file}. "
              "Перезапустите python3 -m argus.web")
        return 0

    if args.command == "status":
        credentials = load_credentials(args.file)
        print(
            f"Вход включён, пользователь «{credentials['username']}»"
            if credentials else "Вход не настроен"
        )
        return 0

    Path(args.file).unlink(missing_ok=True)
    print("Учётные данные удалены. Перезапустите python3 -m argus.web")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
