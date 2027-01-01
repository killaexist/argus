"""Тесты памяти: снимки, версии моделей и поиск без будущих данных."""

import tempfile
import unittest

from decimal import Decimal
from pathlib import Path

from argus.agents import run_pipeline
from argus.memory import (
    record_default_model_versions,
    record_model_version,
    record_snapshot,
    similar_cases,
)
from argus.storage import SQLiteRepository


class TestMemory(unittest.TestCase):

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.storage = SQLiteRepository(
            str(Path(self.temp.name) / "db.sqlite3")
        )

    def tearDown(self):
        self.storage.close()
        self.temp.cleanup()

    def test_similar_cases_exclude_future_and_filter(self):
        early = record_snapshot(
            self.storage,
            {"features": {"5": {"rsi_14": 50, "adx_14": 20}}},
            now_ms=1000,
            symbol="BTCUSDT",
            category="spot",
            available_at_ms=1000,
        )
        closer = record_snapshot(
            self.storage,
            {"features": {"5": {"rsi_14": 55, "adx_14": 20}}},
            now_ms=2000,
            symbol="BTCUSDT",
            category="spot",
            available_at_ms=2000,
        )
        future = record_snapshot(
            self.storage,
            {"features": {"5": {"rsi_14": 55, "adx_14": 20}}},
            now_ms=1500,
            symbol="BTCUSDT",
            category="spot",
            available_at_ms=3000,
        )
        record_snapshot(
            self.storage,
            {"features": {"5": {"rsi_14": 55, "adx_14": 20}}},
            now_ms=500,
            symbol="ETHUSDT",
            category="spot",
            available_at_ms=500,
        )

        found = similar_cases(
            self.storage,
            {"5": {"rsi_14": 54, "adx_14": 20}},
            as_of_ms=2500,
            symbol="BTCUSDT",
            category="spot",
        )
        self.assertEqual(
            [item["snapshot_id"] for item in found],
            [closer, early],
        )
        self.assertNotIn(future, [item["snapshot_id"] for item in found])
        self.assertEqual(found[0]["distance"], 1.0)
        self.assertEqual(found[0]["common_features"], 2)

        before = similar_cases(
            self.storage, {"rsi_14": 54}, as_of_ms=999
        )
        self.assertEqual(before, [])
        self.assertEqual(
            similar_cases(self.storage, {}, as_of_ms=2500), []
        )
        no_overlap = similar_cases(
            self.storage, {"volume": 10}, as_of_ms=2500
        )
        self.assertEqual(no_overlap, [])

    def test_search_validation(self):
        with self.assertRaises(ValueError):
            similar_cases(self.storage, {"rsi_14": 1}, as_of_ms="bad")
        with self.assertRaises(ValueError):
            similar_cases(
                self.storage, {"rsi_14": 1}, as_of_ms=1, limit=0
            )

    def test_model_versions_idempotent(self):
        record_model_version(
            self.storage, "rules", "1.0.0", now_ms=1000,
            parameters={"k": 1}, metrics={"log_loss": 0.4},
        )
        record_model_version(
            self.storage, "rules", "1.0.0", now_ms=2000
        )
        record_default_model_versions(
            self.storage, now_ms=3000,
            agent_models={"technical": "test/model"},
        )
        versions = self.storage.load_model_versions()
        names = {(item["model_name"], item["version"]) for item in versions}
        self.assertIn(("rules", "1.0.0"), names)
        self.assertTrue(any(
            item["model_name"] == "logistic" for item in versions
        ))
        self.assertIn(("agent:technical", "test/model"), names)
        self.assertEqual(
            sum(
                1 for item in versions
                if item["model_name"] == "rules"
                and item["version"] == "1.0.0"
            ),
            1,
        )

    def test_pipeline_saves_snapshot_and_versions(self):
        from tests.test_agents import CONFIG, RESULTS, FakeClient, six_responses

        client = FakeClient(six_responses())
        run_pipeline(
            RESULTS, {}, CONFIG, Decimal("1000"),
            client=client, storage=self.storage, now_ms=1000,
        )
        snapshots = self.storage.load_data_snapshots_until(1000)
        self.assertEqual(len(snapshots), 1)
        self.assertEqual(snapshots[0]["symbol"], "BTCUSDT")
        names = {
            item["model_name"]
            for item in self.storage.load_model_versions()
        }
        self.assertIn("rules", names)
        self.assertIn("agent:technical", names)


if __name__ == "__main__":
    unittest.main()
