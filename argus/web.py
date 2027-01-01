"""Локальный веб-интерфейс только для чтения."""

import argparse
import json

from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .config import load_config


HOST = "127.0.0.1"
STATIC_DIR = Path(__file__).parent / "static"
STATIC_FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
}


def latest_report(directory: str) -> dict | None:
    for path in sorted(Path(directory).glob("market_*.json"), reverse=True):
        try:
            report = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue

        if isinstance(report, dict):
            return report

    return None


def create_server(reports_directory: str, port: int) -> ThreadingHTTPServer:

    class Handler(BaseHTTPRequestHandler):

        def do_GET(self):
            port_number = self.server.server_address[1]
            allowed_hosts = (
                f"{HOST}:{port_number}",
                f"localhost:{port_number}",
            )

            if self.headers.get("Host") not in allowed_hosts:
                self._send_json(HTTPStatus.FORBIDDEN, {"error": "forbidden"})
                return

            path = self.path.split("?", 1)[0]

            if path == "/api/report":
                report = latest_report(reports_directory)

                if report is None:
                    self._send_json(
                        HTTPStatus.NOT_FOUND, {"error": "no reports"}
                    )
                    return

                self._send_json(HTTPStatus.OK, report)
            elif path in STATIC_FILES:
                name, content_type = STATIC_FILES[path]
                self._send(
                    HTTPStatus.OK,
                    content_type,
                    (STATIC_DIR / name).read_bytes(),
                )
            else:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "not found"})

        def _send_json(self, status: HTTPStatus, payload: dict):
            self._send(
                status,
                "application/json; charset=utf-8",
                json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            )

        def _send(self, status: HTTPStatus, content_type: str, body: bytes):
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'self'; frame-ancestors 'none'",
            )
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format, *args):
            pass

    return ThreadingHTTPServer((HOST, port), Handler)


def main() -> int:
    parser = argparse.ArgumentParser(description="ARGUS CORE — Web")
    parser.add_argument("--config", default="config/core.json")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()

    config = load_config(args.config)
    server = create_server(config["reports_directory"], args.port)
    print(f"http://{HOST}:{server.server_address[1]}  (Ctrl+C — выход)")

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
