"""Тесты paper trading, бэктеста и месячной отчётности."""

import math
import tempfile
import unittest

from decimal import Decimal
from pathlib import Path

from argus.backtest import run_backtest
from argus.domain import Candle
from argus.paper import PaperEngine, write_monthly_reports
from argus.performance import (
    calibration,
    monthly_breakdown,
    summarize_trades,
    trade_pnl,
)
from argus.storage import SQLiteRepository


D = Decimal
BASE_MS = 1_000_000_000_000
STEP_MS = 3_600_000
CONFIG = {
    "paper_equity": 1000,
    "risk": {
        "risk_per_trade": 0.005,
        "max_position_share": 0.20,
        "max_open_positions": 3,
        "daily_loss_limit": 0.02,
        "monthly_loss_limit": 0.1,
        "min_reward_risk": 1.5,
        "spot_fee": 0.001,
        "linear_fee": 0.00055,
        "slippage": 0.0005,
        "min_order_value": 5,
    },
    "paper": {
        "evaluation_interval_minutes": 60,
        "evaluation_limit": 100,
        "pending_ttl_hours": 48,
        "min_calibration_samples": 2,
    },
    "backtest": {
        "enabled": True,
        "interval_minutes": 240,
        "history_limit": 200,
        "min_history": 60,
        "horizon_minutes": 240,
        "funding_rate": 0.0001,
        "min_calibration_samples": 10,
    },
}


def make_candle(index: int, price: Decimal, low=None, high=None, category="spot"):
    low = low if low is not None else price - 1
    high = high if high is not None else price + 1
    return Candle(
        "BTCUSDT", 60, BASE_MS + index * STEP_MS,
        price, high, low, price, D(10), price * 10,
        category=category,
    )


def signal(entry="100", stop="95", target="110", category="spot"):
    return {
        "symbol": "BTCUSDT",
        "category": category,
        "side": "buy",
        "confidence": "high",
        "entry": entry,
        "stop": stop,
        "target": target,
        "horizon_minutes": 240,
        "funding_rate": "0.0001",
        "risk": {"quantity": "10"},
        "executable": True,
    }


class TestPerformance(unittest.TestCase):

    def test_trade_pnl(self):
        gross, fees, funding, net = trade_pnl(
            D(100), D(110), D(1), 1, D("0.001"), D("0.0005"),
            D(0), BASE_MS, BASE_MS + 8 * STEP_MS,
        )
        self.assertEqual(gross, D(10))
        self.assertEqual(fees, D("0.315"))
        self.assertEqual(funding, D(0))
        self.assertEqual(net, gross - fees)

    def test_summary_and_calibration(self):
        trades = [
            {"closed_at_ms": BASE_MS + offset, "net_pnl": pnl,
             "confidence": confidence, "fees": "1", "funding": "0"}
            for offset, pnl, confidence in (
                (0, "10", "high"), (1, "0", "medium"), (2, "-5", "low"),
            )
        ]
        summary = summarize_trades(trades, D(1000))
        self.assertEqual(summary["trades"], 3)
        self.assertEqual(summary["win_rate_percent"], 33.33)
        self.assertEqual(summary["net_pnl"], "5.00000000")
        self.assertEqual(summary["max_drawdown"], "5.00000000")
        self.assertIn("2001-09", monthly_breakdown(trades, D(1000)))
        cal = calibration(trades, 1)
        self.assertEqual(cal["high"]["status"], "ok")
        self.assertTrue(cal["calibrated"])


class TestPaper(unittest.TestCase):

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.storage = SQLiteRepository(str(Path(self.temp.name) / "db.sqlite3"))
        self.engine = PaperEngine(self.storage, CONFIG, BASE_MS)

    def tearDown(self):
        self.storage.close()
        self.temp.cleanup()

    def test_fill_target_and_report(self):
        self.storage.save([
            make_candle(0, D(100), low=D(99), high=D(101)),
            make_candle(1, D(108), low=D(100), high=D(111)),
        ])
        position_id = self.engine.register_signal(signal(), BASE_MS)
        self.assertIsNotNone(position_id)
        self.assertIsNone(self.engine.register_signal(signal(), BASE_MS))

        self.engine.update_positions(BASE_MS + 2 * STEP_MS)
        report = self.engine.report(BASE_MS + 2 * STEP_MS)

        self.assertEqual(report["summary"]["trades"], 1)
        self.assertEqual(report["summary"]["wins"], 1)
        self.assertGreater(Decimal(report["account"]["equity"]), D(1000))
        self.assertEqual(report["trades"][0]["close_reason"], "target")
        self.assertEqual(report["trades"][0]["exit_price"], "110")

        monthly = write_monthly_reports(
            self.temp.name, report["trades"], D(1000), 1
        )
        self.assertEqual(len(monthly), 1)
        self.assertTrue(monthly[0].exists())
        self.assertIn("Paper Trading", monthly[0].read_text(encoding="utf-8"))

    def test_stop_loss(self):
        self.storage.save([
            make_candle(0, D(100), low=D(99), high=D(101)),
            make_candle(1, D(96), low=D(94), high=D(100)),
        ])
        self.engine.register_signal(signal(), BASE_MS)
        self.engine.update_positions(BASE_MS + 2 * STEP_MS)
        report = self.engine.report(BASE_MS + 2 * STEP_MS)

        self.assertEqual(report["trades"][0]["close_reason"], "stop")
        self.assertEqual(report["trades"][0]["exit_price"], "95")
        self.assertLess(Decimal(report["summary"]["net_pnl"]), 0)

    def test_pending_expiry(self):
        self.storage.save([
            make_candle(0, D(101), low=D("100.5"), high=D(102)),
        ])
        self.engine.register_signal(signal(), BASE_MS)
        later = BASE_MS + 49 * STEP_MS
        self.engine.update_positions(later)
        report = self.engine.report(later)

        self.assertEqual(report["summary"]["trades"], 0)
        self.assertEqual(report["account"]["pending_orders"], 0)
        statuses = self.engine._all_positions()
        self.assertEqual(statuses[0]["status"], "expired")


    def test_pending_not_filled_after_ttl(self):
        self.storage.save([
            make_candle(0, D(101), low=D("100.5"), high=D(102)),
            make_candle(49, D(100), low=D(99), high=D(101)),
        ])
        self.engine.register_signal(signal(), BASE_MS)
        self.engine.update_positions(BASE_MS + 50 * STEP_MS)

        self.assertEqual(self.engine._all_positions()[0]["status"], "expired")

    def test_frozen_signals_not_registered(self):
        for change in (
            {"category": "linear", "side": "sell"},
            {"symbol": "DOGEUSDT"},
            {"side": "sell"},
        ):
            with self.subTest(change=change):
                frozen = {**signal(), **change}
                self.assertIsNone(
                    self.engine.register_signal(frozen, BASE_MS)
                )

    def test_backtest_ignores_frozen_timelines(self):
        result = run_backtest(
            {("ETHUSDT", "linear"): [make_candle(i, D(100)) for i in range(5)]},
            CONFIG,
            D(1000),
        )

        self.assertEqual(result["trades"], [])
        self.assertEqual(result["symbols"], [])


class TestBacktest(unittest.TestCase):

    def make_series(self, category="spot", count=180):
        candles = []
        previous = D(100)
        for i in range(count):
            price = (
                D(100) + D(i) * D("0.25")
                + D(str(round(math.sin(i / 2) * 2, 4)))
            )
            candles.append(Candle(
                "BTCUSDT", 240, i * 14_400_000,
                previous, price + 1, price - 1, price,
                D(10 + i % 3), price * 10,
                category=category,
            ))
            previous = price
        return candles

    def test_backtest_produces_summary(self):
        series = {
            ("BTCUSDT", "spot"): self.make_series("spot"),
            ("BTCUSDT", "linear"): self.make_series("linear"),
        }
        result = run_backtest(series, CONFIG, D(1000))

        self.assertGreater(result["summary"]["trades"], 0)
        self.assertEqual(result["interval_minutes"], 240)
        self.assertIn("summary", result)
        self.assertIn("monthly", result)
        self.assertIn("high", result["calibration"])
        self.assertEqual(result["symbols"], ["spot:BTCUSDT"])
        self.assertTrue(all(
            trade["category"] == "spot" for trade in result["trades"]
        ))

    def test_empty_backtest(self):
        result = run_backtest({}, CONFIG, D(1000))
        self.assertEqual(result["summary"]["trades"], 0)


if __name__ == "__main__":
    unittest.main()
