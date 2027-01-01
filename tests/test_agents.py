"""Тесты конвейера агентов без вызовов сети."""

import json
import os
import subprocess
import unittest

from decimal import Decimal
from pathlib import Path
from unittest import mock

from argus.agents import (
    MozgClient,
    extract_text,
    parse_json_response,
    run_pipeline,
)
from argus.isolation import agent_environment, without_secrets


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
    "horizon_minutes": 240,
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


class TestAgentIsolation(unittest.TestCase):

    SECRETS = {
        "BYBIT_TESTNET_API_KEY": "k",
        "BYBIT_TESTNET_API_SECRET": "s",
        "BYBIT_API_KEY": "k2",
        "GIGACHAT_TOKEN": "t",
        "OPENAI_API_KEY": "o",
        "DB_PASSWORD": "p",
    }

    def test_agent_environment_is_allowlist_without_secrets(self):
        source = {
            **self.SECRETS,
            "PATH": "/usr/bin", "HOME": "/home/u", "LANG": "C.UTF-8",
            "LC_ALL": "C", "XDG_CONFIG_HOME": "/home/u/.config",
            "HTTPS_PROXY": "http://proxy:3128", "PYTHONPATH": "/project",
            "PWD": "/project", "XDG_AUTH_TOKEN": "x",
        }
        env = agent_environment(source)

        self.assertEqual(set(env), {
            "PATH", "HOME", "LANG", "LC_ALL", "XDG_CONFIG_HOME", "HTTPS_PROXY",
        })

    def test_without_secrets_keeps_regular_variables(self):
        env = without_secrets({**self.SECRETS, "PATH": "/bin", "LANG": "C"})

        self.assertEqual(env, {"PATH": "/bin", "LANG": "C"})

    def test_mozg_runs_isolated(self):
        stdout = json.dumps({"type": "text", "part": {"text": '{"ok": true}'}})
        completed = subprocess.CompletedProcess([], 0, stdout, "")
        seen = {}

        def fake_run(command, **kwargs):
            seen["command"] = command
            seen["kwargs"] = kwargs
            seen["dir_exists"] = Path(kwargs["cwd"]).is_dir()
            seen["dir_empty"] = not any(Path(kwargs["cwd"]).iterdir())
            return completed

        with mock.patch.dict(os.environ, self.SECRETS), \
                mock.patch("argus.agents.subprocess.run", side_effect=fake_run):
            self.assertEqual(MozgClient().run("test/model", "prompt"), {"ok": True})

        command, kwargs = seen["command"], seen["kwargs"]
        workdir = kwargs["cwd"]
        project = Path(__file__).resolve().parents[1]

        self.assertTrue(seen["dir_exists"] and seen["dir_empty"])
        self.assertFalse(Path(workdir).resolve().is_relative_to(project))
        self.assertFalse(Path(workdir).exists())
        self.assertEqual(command[command.index("--dir") + 1], workdir)
        self.assertIn("--pure", command)
        self.assertNotIn("--auto", command)
        self.assertEqual(kwargs["stdin"], subprocess.DEVNULL)
        self.assertTrue(set(self.SECRETS).isdisjoint(kwargs["env"]))
        self.assertNotIn("k", kwargs["env"].values())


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

    def test_linear_and_frozen_data_excluded(self):
        from argus.domain import CurrencyRate, NewsItem

        results = RESULTS + [
            {
                "symbol": "BTCUSDT",
                "category": "linear",
                "last_close": "100",
                "funding_rate_last": "0.0042",
            },
        ]
        external = {
            "news": [NewsItem("test", "News title", "link", "s", 1, 2)],
            "currencies": [
                CurrencyRate("USD", "EUR", Decimal("77.5"), "test", 3)
            ],
            "indices": [],
        }
        linear_proposal = dict(
            PROPOSAL, category="linear", side="sell", horizon_minutes=240
        )
        client = FakeClient([
            {"summary": "ok", "proposals": [linear_proposal]},
        ])

        result = run_pipeline(
            results, external, CONFIG, Decimal("1000"), client=client
        )
        prompt = client.calls[0][1]

        self.assertEqual(result["signals"], [])
        self.assertNotIn('"category": "linear"', prompt)
        self.assertNotIn("0.0042", prompt)
        self.assertNotIn("77.5", prompt)
        self.assertIn("News title", prompt)

    def test_bad_analyst_output(self):
        client = FakeClient([{"summary": "oops"}])

        with self.assertRaises(RuntimeError):
            run_pipeline(
                RESULTS, {}, CONFIG, Decimal("1000"), client=client
            )


if __name__ == "__main__":
    unittest.main()
