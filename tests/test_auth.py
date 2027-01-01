"""Тесты входа в веб-интерфейс."""

import json
import os
import stat
import tempfile
import threading
import unittest

from http.client import HTTPConnection
from pathlib import Path
from unittest import mock

from argus.auth import (
    Authenticator,
    AuthError,
    LoginGuard,
    SessionStore,
    hash_password,
    load_credentials,
    main,
    save_credentials,
    verify_password,
)
from argus.web import create_server


PASSWORD = "correct horse battery"


class Clock:

    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def fast_credentials(username="argus", password=PASSWORD):
    return {"username": username, "password": hash_password(password, n=2 ** 10)}


class TestPasswords(unittest.TestCase):

    def test_hash_and_verify(self):
        record = hash_password(PASSWORD, n=2 ** 10)

        self.assertTrue(verify_password(record, PASSWORD))
        self.assertFalse(verify_password(record, PASSWORD + "x"))
        self.assertNotIn(PASSWORD, json.dumps(record))
        self.assertNotEqual(record["salt"], hash_password(PASSWORD, n=2 ** 10)["salt"])

    def test_broken_record_rejected(self):
        self.assertFalse(verify_password({}, PASSWORD))
        self.assertFalse(verify_password({"hash": "x", "salt": "!", "n": 1,
                                          "r": 1, "p": 1}, PASSWORD))

    def test_save_is_private_and_validated(self):
        with tempfile.TemporaryDirectory() as directory:
            path = str(Path(directory) / "sub" / "auth.json")
            save_credentials(path, "argus", PASSWORD)
            data = load_credentials(path)

            self.assertEqual(data["username"], "argus")
            self.assertTrue(verify_password(data["password"], PASSWORD))
            self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
            self.assertNotIn(PASSWORD, Path(path).read_text(encoding="utf-8"))

            with self.assertRaises(ValueError):
                save_credentials(path, "argus", "short")

            with self.assertRaises(ValueError):
                save_credentials(path, "Bad User", PASSWORD)

            self.assertIsNone(load_credentials(str(Path(directory) / "none")))

    def test_cli_set_password(self):
        with tempfile.TemporaryDirectory() as directory:
            path = str(Path(directory) / "auth.json")

            with mock.patch("argus.auth.getpass.getpass", return_value=PASSWORD), \
                    mock.patch("sys.stdout"):
                self.assertEqual(main(["--file", path, "set-password"]), 0)

            record = load_credentials(path)["password"]
            self.assertTrue(verify_password(record, PASSWORD))

            mismatch = [PASSWORD, "other"]

            with mock.patch("argus.auth.getpass.getpass", side_effect=mismatch), \
                    mock.patch("sys.stderr"):
                self.assertEqual(main(["--file", path, "set-password"]), 1)


class TestGuardAndSessions(unittest.TestCase):

    def test_lockout_after_failures_and_expiry(self):
        clock = Clock()
        guard = LoginGuard(max_failures=3, lock_seconds=60, clock=clock)

        for _ in range(3):
            guard.check("1.2.3.4")
            guard.failure("1.2.3.4")

        with self.assertRaises(AuthError) as context:
            guard.check("1.2.3.4")

        self.assertGreater(context.exception.retry_after, 0)
        guard.check("5.6.7.8")
        clock.now += 61
        guard.check("1.2.3.4")

    def test_global_lockout(self):
        guard = LoginGuard(max_failures=100, global_max_failures=4, clock=Clock())

        for index in range(4):
            guard.failure(f"10.0.0.{index}")

        with self.assertRaises(AuthError):
            guard.check("10.0.0.99")

    def test_session_idle_and_lifetime(self):
        clock = Clock()
        store = SessionStore(lifetime_seconds=100, idle_seconds=30, clock=clock)
        token, session = store.create("argus")

        self.assertEqual(store.get(token)["csrf_token"], session["csrf_token"])
        clock.now += 29
        self.assertIsNotNone(store.get(token))
        clock.now += 31
        self.assertIsNone(store.get(token))

        token, _ = store.create("argus")

        for _ in range(3):
            clock.now += 25
            self.assertIsNotNone(store.get(token))

        clock.now += 25
        self.assertIsNone(store.get(token))

    def test_login_disabled_rejected(self):
        auth = Authenticator(None)

        with self.assertRaises(AuthError):
            auth.login("argus", PASSWORD, "client")

    def test_wrong_user_and_password(self):
        auth = Authenticator(fast_credentials())

        for username, password in (("argus", "wrong"), ("root", PASSWORD), (None, 5)):
            with self.assertRaises(AuthError):
                auth.login(username, password, "client")

        token, _ = auth.login("argus", PASSWORD, "client")
        self.assertIsNotNone(auth.session(f"argus_session={token}"))
        self.assertIsNone(auth.session("argus_session=forged"))


class TestWebAuth(unittest.TestCase):

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        config = json.loads(
            (Path(__file__).parents[1] / "config/core.json").read_text(encoding="utf-8")
        )
        config_path = Path(self.temp.name) / "core.json"
        config_path.write_text(json.dumps(config), encoding="utf-8")
        report = Path(self.temp.name) / "market_1.json"
        report.write_text('{"id": 1}', encoding="utf-8")
        self.auth = Authenticator(
            fast_credentials(),
            guard=LoginGuard(max_failures=3),
        )
        self.server = create_server(
            self.temp.name, 0, config_path=str(config_path),
            public_origin="https://argus.example", authenticator=self.auth,
        )
        self.thread = threading.Thread(target=self.server.serve_forever)
        self.thread.start()
        self.origin = "https://argus.example"

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()
        self.temp.cleanup()

    def request(self, method, path, body=None, headers=None):
        connection = HTTPConnection(*self.server.server_address, timeout=5)
        try:
            connection.request(
                method, path,
                body=None if body is None else json.dumps(body),
                headers=headers or {},
            )
            response = connection.getresponse()
            raw = response.read()
            is_json = "json" in response.getheader("Content-Type", "")
            data = json.loads(raw) if is_json else raw
            return response.status, dict(response.getheaders()), data
        finally:
            connection.close()

    def login(self, password=PASSWORD, client="203.0.113.5"):
        return self.request("POST", "/api/login", {
            "username": "argus", "password": password,
        }, {
            "Content-Type": "application/json",
            "Origin": self.origin,
            "X-Real-IP": client,
            "X-Forwarded-Proto": "https",
        })

    def test_unauthenticated_access_blocked(self):
        status, headers, _ = self.request("GET", "/")
        self.assertEqual(status, 303)
        self.assertEqual(headers["Location"], "/login")

        for path in ("/api/session", "/api/report", "/api/testnet/accounts"):
            status, headers, data = self.request("GET", path)
            self.assertEqual(status, 401)
            self.assertEqual(data["reason"], "auth")
            self.assertNotIn("WWW-Authenticate", headers)

        for path in ("/login", "/login.js", "/style.css"):
            self.assertEqual(self.request("GET", path)[0], 200)

        status, _, _ = self.request("POST", "/api/testnet/transfer", {}, {
            "Content-Type": "application/json", "Origin": self.origin,
        })
        self.assertEqual(status, 401)

    def test_login_session_csrf_and_logout(self):
        status, headers, data = self.login()
        self.assertEqual(status, 200)
        cookie = headers["Set-Cookie"]
        self.assertIn("HttpOnly", cookie)
        self.assertIn("SameSite=Strict", cookie)
        self.assertIn("Secure", cookie)
        session_cookie = cookie.split(";", 1)[0]

        status, _, session = self.request(
            "GET", "/api/session", headers={"Cookie": session_cookie}
        )
        self.assertEqual(status, 200)
        self.assertEqual(session["user"], "argus")
        self.assertEqual(self.request(
            "GET", "/api/report", headers={"Cookie": session_cookie}
        )[0], 200)
        self.assertEqual(self.request(
            "GET", "/login", headers={"Cookie": session_cookie}
        )[0], 303)

        post_headers = {
            "Content-Type": "application/json", "Origin": self.origin,
            "Cookie": session_cookie,
        }
        self.assertEqual(self.request(
            "POST", "/api/unknown", {}, post_headers
        )[0], 403)
        post_headers["X-CSRF-Token"] = session["csrf_token"]
        self.assertEqual(self.request("POST", "/api/unknown", {}, post_headers)[0], 404)

        status, headers, _ = self.request("POST", "/api/logout", {}, post_headers)
        self.assertEqual(status, 200)
        self.assertIn("Max-Age=0", headers["Set-Cookie"])
        self.assertEqual(self.request(
            "GET", "/api/session", headers={"Cookie": session_cookie}
        )[0], 401)

    def test_login_rejects_foreign_origin_and_locks_out(self):
        status, _, _ = self.request("POST", "/api/login", {
            "username": "argus", "password": PASSWORD,
        }, {"Content-Type": "application/json", "Origin": "https://evil.example"})
        self.assertEqual(status, 403)

        for _ in range(3):
            self.assertEqual(self.login("wrong")[0], 401)

        status, headers, _ = self.login()
        self.assertEqual(status, 429)
        self.assertIn("Retry-After", headers)
        self.assertEqual(self.login(client="198.51.100.7")[0], 200)


if __name__ == "__main__":
    unittest.main()
