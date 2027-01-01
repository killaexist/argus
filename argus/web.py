"""Локальный веб-интерфейс ARGUS CORE."""

import argparse
import hmac
import json
import re
import secrets
import subprocess
import sys
import threading
import time

from datetime import UTC, datetime
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, cast
from urllib.parse import parse_qs

from .assets import (
    account_overview,
    convert_options,
    request_quote,
    transfer,
)
from .auth import Authenticator, AuthError
from .bybit_auth import BybitTestnetClient
from .config import load_config
from .execution import build_order, order_link_id, testnet_status
from .health import run_health_check
from .isolation import without_secrets
from .policy import is_tradable
from .quality import build_quality_report
from .storage import SQLiteRepository


HOST = "127.0.0.1"
PROJECT_DIR = Path(__file__).parent.parent
STATIC_DIR = Path(__file__).parent / "static"
STATIC_FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
    "/login": ("login.html", "text/html; charset=utf-8"),
    "/login.js": ("login.js", "text/javascript; charset=utf-8"),
}
PUBLIC_PATHS = {"/login", "/login.js", "/style.css", "/api/login"}
MAX_BODY = 16_384


def _iso_now() -> str:
    return datetime.now(UTC).isoformat()


def latest_report(directory: str) -> dict | None:
    for path in sorted(Path(directory).glob("market_*.json"), reverse=True):
        try:
            report = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue

        if isinstance(report, dict):
            return report

    return None


class AnalysisRunner:

    def __init__(self, config_path: str):
        self.config_path = str(Path(config_path).resolve())
        self._lock = threading.Lock()
        self._state: dict[str, Any] = {"status": "idle"}

    def snapshot(self) -> dict:
        with self._lock:
            return dict(self._state)

    def start(self, offline: bool, no_agents: bool) -> dict:
        with self._lock:
            if self._state.get("status") == "running":
                raise RuntimeError("Анализ уже выполняется")

            self._state = {
                "status": "running",
                "started_at": _iso_now(),
                "offline": offline,
                "no_agents": no_agents,
            }

        thread = threading.Thread(
            target=self._run,
            args=(offline, no_agents),
            daemon=True,
        )
        thread.start()
        return self.snapshot()

    def _run(self, offline: bool, no_agents: bool) -> None:
        command = [sys.executable, "-m", "argus", "--config", self.config_path]

        if offline:
            command.append("--offline")

        if no_agents:
            command.append("--no-agents")

        try:
            process = subprocess.run(
                command,
                cwd=PROJECT_DIR,
                capture_output=True,
                text=True,
                timeout=3600,
                env=without_secrets(),
            )
            output = "\n".join(
                part.strip() for part in (process.stdout, process.stderr)
                if part and part.strip()
            )
            state: dict[str, Any] = {
                "status": "done" if process.returncode == 0 else "failed",
                "returncode": process.returncode,
                "output": output[-8000:],
            }
        except Exception as error:
            state = {"status": "failed", "output": str(error)[-2000:]}

        with self._lock:
            self._state = {
                **self._state,
                **state,
                "finished_at": _iso_now(),
            }


def create_server(
    reports_directory: str,
    port: int,
    config_path: str = "config/core.json",
    client_factory=None,
    analysis_runner=None,
    public_origin: str | None = None,
    authenticator: Authenticator | None = None,
) -> ThreadingHTTPServer:

    csrf_token = secrets.token_urlsafe(32)
    auth = authenticator if authenticator and authenticator.enabled else None
    runner = analysis_runner or AnalysisRunner(config_path)
    execution_lock = threading.Lock()
    submitted_orders = set()
    asset_lock = threading.Lock()
    quotes: dict[str, dict] = {}

    def config() -> dict:
        return load_config(config_path)

    def require_asset_management() -> None:
        if config().get("testnet_asset_management") is not True:
            raise RuntimeError(
                "testnet_asset_management отключён в config/core.json"
            )

    def require_confirmation(body: dict) -> None:
        if body.get("confirmation") != "CONFIRM":
            raise ValueError("Введите CONFIRM для подтверждения")

    def text_field(body: dict, name: str) -> str:
        value = body.get(name)

        if not isinstance(value, str):
            raise ValueError(f"Поле {name} должно быть строкой")

        return value

    def client():
        if client_factory is not None:
            return client_factory()

        return BybitTestnetClient.from_env_file()

    def quality_report() -> dict:
        settings = config()
        storage = SQLiteRepository(settings["database"])

        try:
            return build_quality_report(
                storage, settings, int(time.time() * 1000)
            )
        finally:
            storage.close()

    def health_report() -> dict:
        settings = config()
        database = settings["database"]
        storage = SQLiteRepository(database)

        try:
            return run_health_check(
                storage, settings, db_path=database
            )
        finally:
            storage.close()

    def executable_signals() -> list[dict]:
        report = latest_report(reports_directory) or {}
        signals = (report.get("agents") or {}).get("signals") or []
        return [
            item for item in signals
            if item.get("executable")
            and is_tradable(
                item.get("symbol"), item.get("category"), item.get("side")
            )
        ]

    class Handler(BaseHTTPRequestHandler):

        def do_GET(self):
            if not self._valid_host():
                return

            path, _, raw_query = self.path.partition("?")
            query = {
                key: values[-1] for key, values in parse_qs(raw_query).items()
            }
            session = self._session()

            if auth and session is None and path not in PUBLIC_PATHS:
                if path.startswith("/api/"):
                    self._unauthorized()
                else:
                    self._redirect("/login")
                return

            if path == "/login" and (auth is None or session is not None):
                self._redirect("/")
                return

            try:
                if path == "/api/session":
                    settings = config()
                    self._send_json(HTTPStatus.OK, {
                        "csrf_token": (
                            session["csrf_token"] if session else csrf_token
                        ),
                        "auth": auth is not None,
                        "user": session["username"] if session else None,
                        "testnet_execution": settings.get(
                            "testnet_execution", False
                        ),
                        "testnet_asset_management": settings.get(
                            "testnet_asset_management", False
                        ),
                        "mainnet_execution": False,
                        "job": runner.snapshot(),
                    })
                elif path == "/api/report":
                    report = latest_report(reports_directory)

                    if report is None:
                        self._send_json(
                            HTTPStatus.NOT_FOUND, {"error": "no reports"}
                        )
                        return

                    self._send_json(HTTPStatus.OK, report)
                elif path == "/api/quality":
                    self._send_json(HTTPStatus.OK, quality_report())
                elif path == "/api/health":
                    self._send_json(HTTPStatus.OK, health_report())
                elif path == "/api/testnet/status":
                    self._send_json(HTTPStatus.OK, testnet_status(client()))
                elif path == "/api/testnet/accounts":
                    self._send_json(HTTPStatus.OK, account_overview(client()))
                elif path == "/api/testnet/convert/options":
                    self._send_json(HTTPStatus.OK, convert_options(
                        client(), query.get("account", "")
                    ))
                elif path == "/api/testnet/convert/status":
                    quote_id = query.get("quoteTxId", "")

                    with asset_lock:
                        quote = quotes.get(quote_id)

                    if quote is None:
                        raise ValueError("Котировка не найдена")

                    result = client().convert_result(
                        quote_id, quote["account"]
                    ).get("result", {})
                    self._send_json(HTTPStatus.OK, {
                        "quoteTxId": quote_id,
                        "exchangeStatus": result.get("exchangeStatus"),
                        "fromCoin": result.get("fromCoin"),
                        "toCoin": result.get("toCoin"),
                        "fromAmount": result.get("fromAmount"),
                        "toAmount": result.get("toAmount"),
                    })
                elif path in STATIC_FILES:
                    name, content_type = STATIC_FILES[path]
                    self._send(
                        HTTPStatus.OK,
                        content_type,
                        (STATIC_DIR / name).read_bytes(),
                    )
                else:
                    self._send_json(
                        HTTPStatus.NOT_FOUND, {"error": "not found"}
                    )
            except ValueError as error:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(error)})
            except Exception as error:
                self._send_json(HTTPStatus.BAD_GATEWAY, {"error": str(error)})

        def do_POST(self):
            if not self._valid_host():
                return

            origin = self.headers.get("Origin")

            if origin not in self._origins():
                self._reject(
                    "origin",
                    f"Запрос с неразрешённого адреса {origin or '(без Origin)'}. "
                    f"Откройте интерфейс по адресу {self._origins()[0]}",
                )
                return

            path = self.path.split("?", 1)[0]

            if path == "/api/login":
                self._login()
                return

            session = self._session()

            if auth and session is None:
                self._unauthorized()
                return

            expected_csrf = session["csrf_token"] if session else csrf_token

            if not hmac.compare_digest(
                self.headers.get("X-CSRF-Token", "").encode(),
                expected_csrf.encode(),
            ):
                self._reject(
                    "csrf",
                    "Сессия устарела: сервер перезапущен. Обновите страницу",
                )
                return

            body = self._read_json()

            if body is None:
                return

            try:
                if path == "/api/logout":
                    headers = None

                    if auth:
                        auth.logout(self.headers.get("Cookie"))
                        headers = {"Set-Cookie": auth.clear_cookie(self._secure())}

                    self._send_json(
                        HTTPStatus.OK, {"status": "logged out"}, headers
                    )
                elif path == "/api/analysis":
                    job = runner.start(
                        body.get("offline") is True,
                        body.get("no_agents") is True,
                    )
                    self._send_json(HTTPStatus.ACCEPTED, job)
                elif path == "/api/testnet/orders":
                    self._prepare_orders()
                elif path == "/api/testnet/execute":
                    self._execute_order(body)
                elif path == "/api/testnet/transfer":
                    self._transfer(body)
                elif path == "/api/testnet/convert/quote":
                    self._quote(body)
                elif path == "/api/testnet/convert/confirm":
                    self._confirm_quote(body)
                else:
                    self._send_json(
                        HTTPStatus.NOT_FOUND, {"error": "not found"}
                    )
            except RuntimeError as error:
                self._send_json(HTTPStatus.CONFLICT, {"error": str(error)})
            except (KeyError, TypeError, ValueError) as error:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(error)})
            except Exception as error:
                self._send_json(HTTPStatus.BAD_GATEWAY, {"error": str(error)})

        def _prepare_orders(self):
            if config().get("testnet_execution") is not True:
                raise RuntimeError(
                    "testnet_execution отключён в config/core.json"
                )

            exchange = client()
            orders = []

            for signal in executable_signals():
                instrument = exchange.instrument(
                    signal["symbol"], signal["category"]
                )
                order = build_order(signal, instrument)
                orders.append({
                    "order": order,
                    "signal": {
                        key: signal.get(key)
                        for key in (
                            "symbol", "category", "side", "entry", "stop",
                            "target", "horizon_minutes", "confidence",
                        )
                    },
                    "max_loss": signal.get("risk", {}).get("max_loss"),
                    "submitted": order["orderLinkId"] in submitted_orders,
                })

            self._send_json(HTTPStatus.OK, {"orders": orders})

        def _execute_order(self, body: dict):
            if body.get("confirmation") != "CONFIRM":
                raise ValueError("Введите CONFIRM для отправки")

            if config().get("testnet_execution") is not True:
                raise RuntimeError(
                    "testnet_execution отключён в config/core.json"
                )

            link_id = body.get("orderLinkId")

            if not isinstance(link_id, str):
                raise ValueError("Не задан orderLinkId")

            with execution_lock:
                if link_id in submitted_orders:
                    raise RuntimeError("Ордер уже отправлен из веб-интерфейса")

                matches = [
                    signal for signal in executable_signals()
                    if order_link_id(signal) == link_id
                ]

                if len(matches) != 1:
                    raise ValueError("Сигнал не найден в последнем отчёте")

                signal = matches[0]
                exchange = client()
                instrument = exchange.instrument(
                    signal["symbol"], signal["category"]
                )
                order = build_order(signal, instrument)

                if order["orderLinkId"] != link_id:
                    raise ValueError("Параметры ордера изменились")

                if order["category"] == "linear":
                    exchange.set_leverage(order["symbol"], 1)

                response = exchange.create_order(order)
                submitted_orders.add(link_id)

            self._send_json(HTTPStatus.OK, {
                "status": "submitted",
                "symbol": order["symbol"],
                "category": order["category"],
                "orderId": response.get("orderId"),
                "orderLinkId": response.get("orderLinkId", link_id),
            })

        def _transfer(self, body: dict):
            require_confirmation(body)
            require_asset_management()

            with asset_lock:
                result = transfer(
                    client(),
                    text_field(body, "fromAccount"),
                    text_field(body, "toAccount"),
                    text_field(body, "coin"),
                    text_field(body, "amount"),
                )

            self._send_json(HTTPStatus.OK, result)

        def _quote(self, body: dict):
            require_asset_management()
            quote = request_quote(
                client(),
                text_field(body, "account"),
                text_field(body, "fromCoin"),
                text_field(body, "toCoin"),
                text_field(body, "amount"),
            )

            if not quote.get("quoteTxId"):
                raise RuntimeError("Bybit не вернул котировку")

            with asset_lock:
                now = time.time() * 1000

                for key in [
                    key for key, item in quotes.items()
                    if item["expiredTime"] < now - 600_000
                ]:
                    quotes.pop(key)

                quotes[quote["quoteTxId"]] = {**quote, "used": False}

            self._send_json(HTTPStatus.OK, quote)

        def _confirm_quote(self, body: dict):
            require_confirmation(body)
            require_asset_management()
            quote_id = body.get("quoteTxId")

            if not isinstance(quote_id, str):
                raise ValueError("Котировка не найдена")

            with asset_lock:
                quote = quotes.get(quote_id)

                if quote is None:
                    raise ValueError("Котировка не найдена")

                if quote["used"]:
                    raise RuntimeError("Котировка уже использована")

                if quote["expiredTime"] <= time.time() * 1000:
                    raise RuntimeError("Котировка истекла, запросите новую")

                quote["used"] = True

            result = client().convert_execute(quote_id)
            self._send_json(HTTPStatus.OK, {
                "quoteTxId": quote_id,
                "exchangeStatus": result.get("exchangeStatus"),
            })

        def _read_json(self) -> dict | None:
            content_type = self.headers.get("Content-Type", "").split(";")[0]

            if content_type != "application/json":
                self._send_json(
                    HTTPStatus.UNSUPPORTED_MEDIA_TYPE,
                    {"error": "expected application/json"},
                )
                return None

            try:
                length = int(self.headers.get("Content-Length", "0"))

                if not 0 <= length <= MAX_BODY:
                    raise ValueError("invalid body size")

                body = json.loads(self.rfile.read(length) or b"{}")

                if not isinstance(body, dict):
                    raise ValueError("expected JSON object")
            except (ValueError, json.JSONDecodeError):
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "invalid JSON"})
                return None

            return body

        def _session(self) -> dict | None:
            return auth.session(self.headers.get("Cookie")) if auth else None

        def _client(self) -> str:
            address = self.client_address[0]
            forwarded = self.headers.get("X-Real-IP", "").strip()

            if address in ("127.0.0.1", "::1") and forwarded:
                return forwarded[:64]

            return address

        def _secure(self) -> bool:
            return (
                self.headers.get("Origin", "").startswith("https://")
                or (
                    self.client_address[0] in ("127.0.0.1", "::1")
                    and self.headers.get("X-Forwarded-Proto") == "https"
                )
            )

        def _login(self):
            if auth is None:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "вход не настроен"})
                return

            body = self._read_json()

            if body is None:
                return

            client = self._client()

            try:
                token, session = auth.login(
                    body.get("username"), body.get("password"), client
                )
            except AuthError as error:
                locked = error.retry_after > 0
                sys.stderr.write(
                    f"[argus.web] login {'locked' if locked else 'failed'}: "
                    f"client={client!r}\n"
                )
                self._send_json(
                    HTTPStatus.TOO_MANY_REQUESTS if locked
                    else HTTPStatus.UNAUTHORIZED,
                    {"error": str(error), "reason": "login"},
                    {"Retry-After": str(error.retry_after)} if locked else None,
                )
                return

            self._send_json(
                HTTPStatus.OK,
                {"user": session["username"]},
                {"Set-Cookie": auth.cookie(token, self._secure())},
            )

        def _unauthorized(self):
            self._send_json(HTTPStatus.UNAUTHORIZED, {
                "error": "Требуется вход",
                "reason": "auth",
            })

        def _redirect(self, location: str):
            self.send_response(HTTPStatus.SEE_OTHER)
            self.send_header("Location", location)
            self.send_header("Content-Length", "0")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()

        def _reject(self, reason: str, message: str):
            sys.stderr.write(
                f"[argus.web] 403 {reason}: {self.command} "
                f"{self.path.split('?', 1)[0]} "
                f"Host={self.headers.get('Host')!r} "
                f"Origin={self.headers.get('Origin')!r}\n"
            )
            self._send_json(HTTPStatus.FORBIDDEN, {
                "error": message,
                "reason": reason,
            })

        def _port(self) -> int:
            address = cast(tuple, self.server.server_address)
            return int(address[1])

        def _origins(self) -> tuple[str, ...]:
            port_number = self._port()
            local = (
                f"http://{HOST}:{port_number}",
                f"http://localhost:{port_number}",
            )
            return local + ((public_origin,) if public_origin else ())

        def _valid_host(self) -> bool:
            port_number = self._port()
            allowed = (
                f"{HOST}:{port_number}",
                f"localhost:{port_number}",
            )

            if self.headers.get("Host") in allowed:
                return True

            self._reject(
                "host",
                f"Неразрешённый адрес {self.headers.get('Host')!r}. "
                f"Откройте http://{allowed[0]}",
            )
            return False

        def _send_json(
            self,
            status: HTTPStatus,
            payload: dict,
            headers: dict | None = None,
        ):
            self._send(
                status,
                "application/json; charset=utf-8",
                json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                headers,
            )

        def _send(
            self,
            status: HTTPStatus,
            content_type: str,
            body: bytes,
            headers: dict | None = None,
        ):
            self.send_response(status)

            for name, value in (headers or {}).items():
                self.send_header(name, value)

            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'self'; frame-ancestors 'none'; "
                "base-uri 'none'; form-action 'self'",
            )
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format, *args):
            pass

    server = ThreadingHTTPServer((HOST, port), Handler)
    server.daemon_threads = True
    return server


def main() -> int:
    parser = argparse.ArgumentParser(description="ARGUS CORE — Web")
    parser.add_argument("--config", default="config/core.json")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument(
        "--public-origin",
        help="https://домен обратного прокси (требует пароль)",
    )
    parser.add_argument("--auth-file", default="data/web_auth.json")
    args = parser.parse_args()

    if args.public_origin and not re.fullmatch(
        r"https://[a-z0-9.-]+(:\d+)?", args.public_origin
    ):
        parser.error("--public-origin: ожидается https://домен без пути")

    try:
        authenticator = Authenticator.from_file(args.auth_file)
    except (OSError, ValueError) as error:
        parser.error(f"учётные данные: {error}")

    if args.public_origin and not authenticator.enabled:
        parser.error(
            "--public-origin требует входа по паролю. "
            "Сначала выполните: python3 -m argus.auth set-password"
        )

    config = load_config(args.config)
    server = create_server(
        config["reports_directory"],
        args.port,
        config_path=args.config,
        public_origin=args.public_origin,
        authenticator=authenticator,
    )
    print(f"http://{HOST}:{server.server_address[1]}  (Ctrl+C — выход)")
    credentials = authenticator.credentials or {}
    print(
        f"Вход по паролю: {credentials.get('username', '')}"
        if authenticator.enabled
        else "Вход по паролю не настроен: python3 -m argus.auth set-password"
    )

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
