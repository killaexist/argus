"""Тесты конвейера агентов без вызовов сети."""

import json
import unittest

from decimal import Decimal

from argus.agents import (
    extract_text,
    parse_json_response,
    run_pipeline,
)


RESULTS = [{
    "symbol": "BTCUSDT",
    "category": "spot",
    "last_close": "100",
    "features": {"5": {"trend": "up", "rsi_14": 55}},
}]

CONFIG = {
    "models": {
        "analyst": "test/analyst",
        "critic": "test/critic",
        "verifier": "test/verifier",
    },
    "timeout_seconds": 10,
    "max_proposals": 3,
}

PROPOSAL = {
    "symbol": "BTCUSDT",
    "category": "spot",
    "side": "buy",
    "entry": 100,
    "stop": 95,
    "target": 115,
    "horizon_days": 7,
    "confidence": "medium",
    "rationale": "trend",
    "risks": ["volatility"],
}


class FakeClient:

    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def run(self, model, prompt):
        self.calls.append((model, prompt))
        return self.responses.pop(0)


class TestMozgParsing(unittest.TestCase):

    def test_extract_text(self):
        stdout = "\n".join([
            json.dumps({"type": "step_start"}),
            json.dumps({"type": "text", "part": {"text": '{"ok":'}}),
            json.dumps({"type": "text", "part": {"text": " true}"}}),
        ])

        self.assertEqual(extract_text(stdout), '{"ok": true}')

    def test_extract_text_missing(self):
        with self.assertRaises(RuntimeError):
            extract_text(json.dumps({"type": "step_start"}))

    def test_parse_fenced_json(self):
        self.assertEqual(
            parse_json_response('```json\n{"a": 1}\n```'),
            {"a": 1},
        )

    def test_parse_invalid(self):
        with self.assertRaises(RuntimeError):
            parse_json_response("no json here")


class TestPipeline(unittest.TestCase):

    def test_approved_signal(self):
        client = FakeClient([
            {"summary": "ok", "proposals": [PROPOSAL]},
            {"summary": "fine", "reviews": []},
            {"summary": "accept", "decisions": [{
                "symbol": "BTCUSDT", "category": "spot", "side": "buy",
                "decision": "approved", "confidence": "high",
                "reasons": ["confirmed"],
            }]},
        ])

        result = run_pipeline(
            RESULTS, {}, CONFIG, Decimal("1000"), client=client
        )

        self.assertEqual(len(client.calls), 3)
        self.assertEqual(client.calls[0][0], "test/analyst")
        self.assertEqual(len(result["signals"]), 1)

        signal = result["signals"][0]
        self.assertEqual(signal["confidence"], "high")
        self.assertTrue(signal["executable"])
        self.assertTrue(signal["risk"]["approved"])
        self.assertLessEqual(
            Decimal(signal["risk"]["max_loss"]), Decimal("10")
        )

    def test_rejected_and_invalid_proposals(self):
        invalid = dict(PROPOSAL, symbol="ETHUSDT")
        short_spot = dict(PROPOSAL, side="sell")
        rejected = dict(PROPOSAL)
        client = FakeClient([
            {"summary": "ok",
             "proposals": [invalid, short_spot, rejected]},
            {"summary": "fine", "reviews": []},
            {"summary": "accept", "decisions": [{
                "symbol": "BTCUSDT", "category": "spot", "side": "buy",
                "decision": "rejected", "confidence": "low",
                "reasons": ["weak"],
            }]},
        ])

        result = run_pipeline(
            RESULTS, {}, CONFIG, Decimal("1000"), client=client
        )

        self.assertEqual(result["signals"], [])

    def test_risk_rejection_kept_visible(self):
        risky = dict(PROPOSAL, stop=99, target=102)
        client = FakeClient([
            {"summary": "ok", "proposals": [risky]},
            {"summary": "fine", "reviews": []},
            {"summary": "accept", "decisions": [{
                "symbol": "BTCUSDT", "category": "spot", "side": "buy",
                "decision": "approved", "confidence": "medium",
                "reasons": ["confirmed"],
            }]},
        ])

        result = run_pipeline(
            RESULTS, {}, CONFIG, Decimal("1000"), client=client
        )

        signal = result["signals"][0]
        self.assertFalse(signal["executable"])
        self.assertFalse(signal["risk"]["approved"])

    def test_no_proposals_stops_pipeline(self):
        client = FakeClient([
            {"summary": "no data", "proposals": []},
        ])

        result = run_pipeline(
            RESULTS, {}, CONFIG, Decimal("1000"), client=client
        )

        self.assertEqual(len(client.calls), 1)
        self.assertIsNone(result["critic"])
        self.assertEqual(result["signals"], [])

    def test_bad_analyst_output(self):
        client = FakeClient([{"summary": "oops"}])

        with self.assertRaises(RuntimeError):
            run_pipeline(
                RESULTS, {}, CONFIG, Decimal("1000"), client=client
            )


if __name__ == "__main__":
    unittest.main()
