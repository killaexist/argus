"""Тесты веб-интерфейса."""

import json
import tempfile
import threading
import unittest

from http.client import HTTPConnection
from pathlib import Path

from argus.web import create_server


class TestWeb(unittest.TestCase):

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.server = create_server(self.temp.name, 0)
        self.thread = threading.Thread(target=self.server.serve_forever)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()
        self.temp.cleanup()

    def get(self, path, headers=None):
        connection = HTTPConnection(*self.server.server_address, timeout=5)
        try:
            connection.request("GET", path, headers=headers or {})
            response = connection.getresponse()
            return response.status, response.read()
        finally:
            connection.close()

    def write(self, name, text):
        (Path(self.temp.name) / name).write_text(text, encoding="utf-8")

    def test_no_reports(self):
        self.assertEqual(self.get("/api/report")[0], 404)

    def test_latest_valid_report(self):
        self.write("market_1.json", json.dumps({"id": 1}))
        self.write("market_2.json", json.dumps({"id": 2}))
        self.write("market_3.json", "{")
        status, body = self.get("/api/report")

        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body), {"id": 2})

    def test_static_and_unknown_paths(self):
        for path in ("/", "/app.js", "/style.css"):
            self.assertEqual(self.get(path)[0], 200)

        self.assertEqual(self.get("/../.env")[0], 404)
        self.assertEqual(self.get("/.env")[0], 404)

    def test_foreign_host_rejected(self):
        self.assertEqual(
            self.get("/api/report", {"Host": "evil.example"})[0], 403
        )


if __name__ == "__main__":
    unittest.main()
