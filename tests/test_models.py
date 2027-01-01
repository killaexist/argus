"""Тесты базовых моделей и выбора по out-of-sample метрике."""

import unittest

from decimal import Decimal
from unittest import mock

from argus.domain import Candle
from argus.models import (
    LightGBMModel,
    LogisticRegression,
    RuleModel,
    build_dataset,
    choose_model,
    evaluate_probabilities,
    extract_feature_row,
    fit_and_compare,
    fit_and_compare_on_candles,
    lightgbm_available,
)


D = Decimal


def make_candles(count=200, wave=True):
    candles = []
    price = D(1000)

    for index in range(count):
        if wave:
            price = D(1000) + D((index % 20) * 5)
        else:
            price += D(1)

        candles.append(Candle(
            "TESTUSDT", 60, index * 3_600_000,
            price, price + 1, price - 1, price,
            D(1), D(1000),
        ))

    return candles


def make_rows():
    rows = []
    labels = []

    for value in range(-20, 21):
        rows.append({
            "feature": float(value),
            "noise": float((value * 7) % 5),
        })
        labels.append(1 if value > 0 else 0)

    return rows, labels


class TestModels(unittest.TestCase):

    def test_logistic_regression_learns_separable(self):
        rows, labels = make_rows()
        model = LogisticRegression().fit(rows, labels)
        probabilities = model.predict_proba(rows)
        metrics = evaluate_probabilities(probabilities, labels)

        self.assertGreaterEqual(metrics["accuracy"], 0.95)
        self.assertTrue(all(0.0 <= p <= 1.0 for p in probabilities))
        self.assertGreater(
            probabilities[-1], probabilities[0]
        )
        self.assertEqual(
            model.predict(rows),
            [1 if value > 0 else 0 for value in range(-20, 21)],
        )

    def test_logistic_validation(self):
        with self.assertRaises(ValueError):
            LogisticRegression().fit([], [])
        with self.assertRaises(ValueError):
            LogisticRegression().fit(
                [{"a": 1.0}], [2]
            )
        with self.assertRaises(ValueError):
            LogisticRegression().fit(
                [{"a": 1.0}, {"b": 2.0}], [0, 1]
            )
        with self.assertRaises(RuntimeError):
            LogisticRegression().predict_proba([{"a": 1.0}])

    def test_rule_model_bounds(self):
        rows, _ = make_rows()
        model = RuleModel()
        probabilities = model.predict_proba([
            {"trend_score": 1.0, "rsi_14": 25.0,
             "macd_histogram": 1.0},
            {"trend_score": -1.0, "rsi_14": 80.0,
             "macd_histogram": -1.0},
        ])
        self.assertEqual(probabilities, [0.95, 0.05])

    def test_choose_model_only_accepts_better_complex(self):
        simple = {"log_loss": 0.5}
        better = {"log_loss": 0.4}
        worse = {"log_loss": 0.5}
        self.assertEqual(choose_model(simple, better), "logistic")
        self.assertEqual(choose_model(simple, worse), "rules")

        with self.assertRaises(ValueError):
            choose_model({"accuracy": 0.5}, {"accuracy": 0.7})

    def test_fit_and_compare(self):
        rows, labels = make_rows()
        report = fit_and_compare(
            rows[:30], labels[:30], rows[30:], labels[30:]
        )
        self.assertIn(report["selected"], report["candidates"])
        self.assertEqual(
            report["accepted_complex"],
            report["selected"] != "rules",
        )
        self.assertEqual(report["test_samples"], len(rows) - 30)
        self.assertIn("rules", report["models"])
        self.assertIn("logistic", report["models"])

        better_report = fit_and_compare(
            rows[:30],
            labels[:30],
            rows[30:],
            labels[30:],
        )
        self.assertEqual(
            better_report["accepted_complex"],
            better_report["models"]["logistic"]["log_loss"]
            < better_report["models"]["rules"]["log_loss"],
        )

    def test_feature_extraction(self):
        row = extract_feature_row({
            "rsi_14": 55.5,
            "macd_histogram": "0.25",
            "adx_14": 20,
            "atr_percent": "1.5",
            "volatility_20_percent": 0.5,
            "trend": "up",
            "bad": "NaN",
        })
        self.assertEqual(row["trend_score"], 1.0)
        self.assertEqual(row["macd_histogram"], 0.25)
        self.assertEqual(extract_feature_row({})["rsi_14"], 0.0)

    def test_dataset_is_chronological_and_uses_prefixes(self):
        candles = make_candles(120)
        rows = build_dataset(candles, horizon_minutes=240)
        self.assertGreater(len(rows), 5)
        self.assertTrue(all(
            left["as_of_ms"] <= right["as_of_ms"]
            for left, right in zip(rows, rows[1:], strict=False)
        ))

        changed = list(candles)
        last = changed[-1]
        changed[-1] = Candle(
            last.symbol, last.interval, last.timestamp_ms,
            last.open, last.high, last.low, D(9999),
            last.volume, last.turnover,
        )
        changed_rows = build_dataset(changed, horizon_minutes=240)
        self.assertEqual(rows[:-1], changed_rows[:-1])

        self.assertEqual(
            build_dataset(candles[:60], horizon_minutes=240 * 10),
            [],
        )
        with self.assertRaises(ValueError):
            build_dataset([], horizon_minutes=240)

    def test_without_lightgbm_extra_skips_it(self):
        rows, labels = make_rows()
        with mock.patch(
            "argus.models.lightgbm_available", return_value=False
        ):
            report = fit_and_compare(
                rows[:30], labels[:30], rows[30:], labels[30:]
            )
        self.assertNotIn("lightgbm", report["models"])
        self.assertEqual(
            report["candidates"], ["rules", "logistic"]
        )

    @unittest.skipUnless(lightgbm_available(), "lightgbm не установлен")
    def test_lightgbm_nonlinear_data(self):
        rows = []
        labels = []

        for x in range(-5, 6):
            for y in range(-5, 6):
                rows.append({"x": float(x), "y": float(y)})
                labels.append(
                    1 if x * x + y * y >= 8 else 0
                )

        model = LightGBMModel(n_estimators=30).fit(rows, labels)
        probabilities = model.predict_proba(rows)
        metrics = evaluate_probabilities(probabilities, labels)
        self.assertGreaterEqual(metrics["accuracy"], 0.9)
        self.assertTrue(all(0.0 <= p <= 1.0 for p in probabilities))

        single = LightGBMModel().fit(
            [{"x": 1.0}, {"x": 2.0}], [1, 1]
        )
        self.assertEqual(single.predict_proba([{"x": 2.0}]), [1.0])
        with self.assertRaises(RuntimeError):
            LightGBMModel().predict_proba([{"x": 1.0}])
        with self.assertRaises(ValueError):
            LightGBMModel(num_leaves=1)

    @unittest.skipUnless(lightgbm_available(), "lightgbm не установлен")
    def test_lightgbm_participates_in_comparison(self):
        rows, labels = make_rows()
        report = fit_and_compare(
            rows[:30], labels[:30], rows[30:], labels[30:]
        )
        self.assertIn("lightgbm", report["models"])
        self.assertIn("lightgbm", report["candidates"])
        ordered = report["candidates"]
        expected = min(
            ordered, key=lambda name: report["models"][name]["log_loss"]
        )
        self.assertEqual(report["selected"], expected)
        self.assertEqual(
            report["accepted_complex"], expected != "rules"
        )

    def test_fit_on_candles(self):
        report = fit_and_compare_on_candles(
            make_candles(200), horizon_minutes=240
        )
        self.assertIn(report["selected"], report["candidates"])
        self.assertEqual(
            report["accepted_complex"],
            report["selected"] != "rules",
        )
        self.assertIn("samples", report)

        with self.assertRaises(ValueError):
            fit_and_compare_on_candles(make_candles(54))
        with self.assertRaises(ValueError):
            fit_and_compare_on_candles(
                make_candles(200), train_ratio=1.0
            )


if __name__ == "__main__":
    unittest.main()
