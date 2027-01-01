"""Базовые модели: правила и логистическая регрессия на stdlib."""

import math

from .domain import Candle
from .indicators import MIN_CANDLES, build_features


MODEL_FEATURE_KEYS = (
    "rsi_14",
    "macd_histogram",
    "adx_14",
    "atr_percent",
    "volatility_20_percent",
    "trend_score",
)
_EPSILON = 1e-12


def lightgbm_available() -> bool:
    try:
        import lightgbm  # noqa: F401
        import numpy  # noqa: F401
    except ImportError:
        return False

    return True


def _import_lightgbm():
    try:
        import lightgbm as lgb
        import numpy as np
    except ImportError as error:
        raise RuntimeError(
            "LightGBM требует optional extra: "
            "pip install -e '.[ml]'"
        ) from error

    return lgb, np


def extract_feature_row(features: dict) -> dict[str, float]:
    def number(key: str) -> float:
        try:
            value = float(features.get(key, 0))
        except (TypeError, ValueError):
            value = 0.0
        return value if math.isfinite(value) else 0.0

    trend_score = {
        "up": 1.0,
        "down": -1.0,
        "flat": 0.0,
    }.get(str(features.get("trend", "")), 0.0)

    return {
        "rsi_14": number("rsi_14"),
        "macd_histogram": number("macd_histogram"),
        "adx_14": number("adx_14"),
        "atr_percent": number("atr_percent"),
        "volatility_20_percent": number("volatility_20_percent"),
        "trend_score": trend_score,
    }


class RuleModel:
    """Простая детерминированная модель на правилах."""

    name = "rules"

    def predict_proba(
        self, rows: list[dict[str, float]]
    ) -> list[float]:
        probabilities = []

        for row in rows:
            score = 0.0
            if row.get("trend_score", 0.0) > 0:
                score += 0.2
            elif row.get("trend_score", 0.0) < 0:
                score -= 0.2

            rsi_value = row.get("rsi_14", 50.0)
            if rsi_value < 30:
                score += 0.2
            elif rsi_value > 70:
                score -= 0.2

            if row.get("macd_histogram", 0.0) > 0:
                score += 0.1
            elif row.get("macd_histogram", 0.0) < 0:
                score -= 0.1

            probabilities.append(min(0.95, max(0.05, 0.5 + score)))

        return probabilities


class LogisticRegression:
    """Бинарная логистическая регрессия с L2 и стандартизацией."""

    name = "logistic"

    def __init__(
        self,
        learning_rate: float = 0.5,
        epochs: int = 300,
        l2: float = 0.001,
    ):
        if learning_rate <= 0 or epochs <= 0 or l2 < 0:
            raise ValueError("Некорректные параметры обучения")

        self.learning_rate = learning_rate
        self.epochs = epochs
        self.l2 = l2
        self.keys: tuple[str, ...] = ()
        self.means: list[float] = []
        self.stds: list[float] = []
        self.weights: list[float] = []
        self.bias = 0.0

    @staticmethod
    def _sigmoid(value: float) -> float:
        if value >= 0:
            return 1.0 / (1.0 + math.exp(-value))
        exp_value = math.exp(value)
        return exp_value / (1.0 + exp_value)

    def fit(
        self,
        rows: list[dict[str, float]],
        labels: list[int],
    ) -> "LogisticRegression":
        if not rows or len(rows) != len(labels):
            raise ValueError("Нужны непустые строки и метки одинаковой длины")

        self.keys = tuple(sorted(rows[0].keys()))
        matrix = []

        for row in rows:
            if set(row.keys()) != set(self.keys):
                raise ValueError("Разный набор признаков в строках")

            matrix.append([float(row[key]) for key in self.keys])

        for label in labels:
            if label not in (0, 1):
                raise ValueError("Метки должны быть 0 или 1")

        count = len(matrix)
        dimension = len(self.keys)
        self.means = [
            sum(row[index] for row in matrix) / count
            for index in range(dimension)
        ]
        self.stds = []

        for index in range(dimension):
            variance = sum(
                (row[index] - self.means[index]) ** 2
                for row in matrix
            ) / count
            deviation = math.sqrt(variance)
            self.stds.append(deviation if deviation > 0 else 1.0)

        normalized = [
            [
                (row[index] - self.means[index]) / self.stds[index]
                for index in range(dimension)
            ]
            for row in matrix
        ]
        self.weights = [0.0] * dimension
        self.bias = 0.0

        for _ in range(self.epochs):
            weight_gradients = [0.0] * dimension
            bias_gradient = 0.0

            for sample, label in zip(
                normalized, labels, strict=True
            ):
                linear = self.bias + sum(
                    weight * value
                    for weight, value in zip(
                        self.weights, sample, strict=True
                    )
                )
                error = self._sigmoid(linear) - label
                bias_gradient += error

                for index, value in enumerate(sample):
                    weight_gradients[index] += error * value

            self.bias -= self.learning_rate * bias_gradient / count

            for index in range(dimension):
                gradient = (
                    weight_gradients[index] / count
                    + self.l2 * self.weights[index]
                )
                self.weights[index] -= self.learning_rate * gradient

        return self

    def predict_proba(
        self, rows: list[dict[str, float]]
    ) -> list[float]:
        if not self.keys:
            raise RuntimeError("Модель не обучена")

        probabilities = []

        for row in rows:
            features = [
                (float(row[key]) - self.means[index])
                / self.stds[index]
                for index, key in enumerate(self.keys)
            ]
            linear = self.bias + sum(
                weight * value
                for weight, value in zip(
                    self.weights, features, strict=True
                )
            )
            probabilities.append(self._sigmoid(linear))

        return probabilities

    def predict(
        self, rows: list[dict[str, float]], threshold: float = 0.5
    ) -> list[int]:
        return [
            1 if probability >= threshold else 0
            for probability in self.predict_proba(rows)
        ]


class LightGBMModel:
    """Градиентный бустинг LightGBM (optional extra `ml`)."""

    name = "lightgbm"

    def __init__(
        self,
        num_leaves: int = 7,
        learning_rate: float = 0.1,
        n_estimators: int = 50,
        min_child_samples: int = 2,
    ):
        if (
            num_leaves < 2
            or learning_rate <= 0
            or n_estimators <= 0
            or min_child_samples <= 0
        ):
            raise ValueError("Некорректные параметры LightGBM")

        self.num_leaves = num_leaves
        self.learning_rate = learning_rate
        self.n_estimators = n_estimators
        self.min_child_samples = min_child_samples
        self.keys: tuple[str, ...] = ()
        self.booster = None
        self.constant: float | None = None

    def fit(
        self,
        rows: list[dict[str, float]],
        labels: list[int],
    ) -> "LightGBMModel":
        lgb, np = _import_lightgbm()

        if not rows or len(rows) != len(labels):
            raise ValueError("Нужны непустые строки и метки одинаковой длины")

        self.keys = tuple(sorted(rows[0].keys()))

        for row in rows:
            if set(row.keys()) != set(self.keys):
                raise ValueError("Разный набор признаков в строках")

        for label in labels:
            if label not in (0, 1):
                raise ValueError("Метки должны быть 0 или 1")

        if len(set(labels)) < 2:
            self.constant = sum(labels) / len(labels)
            self.booster = None
            return self

        matrix = np.asarray([
            [float(row[key]) for key in self.keys]
            for row in rows
        ], dtype=float)
        params = {
            "objective": "binary",
            "metric": "binary_logloss",
            "verbosity": -1,
            "num_leaves": self.num_leaves,
            "learning_rate": self.learning_rate,
            "min_data_in_leaf": self.min_child_samples,
            "seed": 42,
            "deterministic": True,
            "force_col_wise": True,
            "num_threads": 1,
            "bagging_fraction": 1.0,
            "feature_fraction": 1.0,
        }
        self.constant = None
        dataset = lgb.Dataset(matrix, label=labels)
        self.booster = lgb.train(
            params, dataset, num_boost_round=self.n_estimators
        )
        return self

    def predict_proba(
        self, rows: list[dict[str, float]]
    ) -> list[float]:
        if self.constant is not None:
            return [self.constant] * len(rows)

        if self.booster is None or not self.keys:
            raise RuntimeError("Модель не обучена")

        _, np = _import_lightgbm()
        matrix = np.asarray([
            [float(row[key]) for key in self.keys]
            for row in rows
        ], dtype=float)

        if matrix.size == 0:
            return []

        values = self.booster.predict(matrix)
        return [
            min(1.0, max(0.0, float(value)))
            for value in values
        ]


def evaluate_probabilities(
    probabilities: list[float], labels: list[int]
) -> dict:
    if not probabilities or len(probabilities) != len(labels):
        raise ValueError("Нужны вероятности и метки одинаковой длины")

    correct = 0
    log_loss = 0.0
    brier = 0.0

    for probability, label in zip(probabilities, labels, strict=True):
        if not 0.0 <= probability <= 1.0:
            raise ValueError("Вероятность вне диапазона [0, 1]")

        if label not in (0, 1):
            raise ValueError("Метки должны быть 0 или 1")

        predicted = 1 if probability >= 0.5 else 0
        if predicted == label:
            correct += 1

        clipped = min(1.0 - _EPSILON, max(_EPSILON, probability))
        if label == 1:
            log_loss -= math.log(clipped)
        else:
            log_loss -= math.log(1.0 - clipped)

        brier += (probability - label) ** 2

    count = len(labels)
    return {
        "samples": count,
        "accuracy": round(correct / count, 6),
        "log_loss": round(log_loss / count, 6),
        "brier": round(brier / count, 6),
    }


def choose_model(
    simple_metrics: dict,
    complex_metrics: dict,
    metric: str = "log_loss",
) -> str:
    if metric not in simple_metrics or metric not in complex_metrics:
        raise ValueError(f"Нет метрики {metric}")

    if complex_metrics[metric] < simple_metrics[metric]:
        return "logistic"

    return "rules"


def fit_and_compare(
    train_rows: list[dict[str, float]],
    train_labels: list[int],
    test_rows: list[dict[str, float]],
    test_labels: list[int],
    metric: str = "log_loss",
    include_lightgbm: bool = True,
) -> dict:
    if not test_rows:
        raise ValueError("Пустая тестовая выборка")

    predictions: dict[str, list[float]] = {
        "rules": RuleModel().predict_proba(test_rows),
    }
    logistic = LogisticRegression().fit(train_rows, train_labels)
    predictions["logistic"] = logistic.predict_proba(test_rows)
    candidates = ["rules", "logistic"]

    if include_lightgbm and lightgbm_available():
        lightgbm_model = LightGBMModel().fit(
            train_rows, train_labels
        )
        predictions["lightgbm"] = lightgbm_model.predict_proba(
            test_rows
        )
        candidates.append("lightgbm")

    metrics = {
        name: evaluate_probabilities(values, test_labels)
        for name, values in predictions.items()
    }
    selected = "rules"

    for name in candidates[1:]:
        if metrics[name][metric] < metrics[selected][metric]:
            selected = name

    accepted = selected != "rules"
    return {
        "models": metrics,
        "candidates": candidates,
        "metric": metric,
        "selected": selected,
        "accepted_complex": accepted,
        "lightgbm_available": lightgbm_available(),
        "train_samples": len(train_rows),
        "test_samples": len(test_rows),
    }


def build_dataset(
    candles: list[Candle], horizon_minutes: int = 240
) -> list[dict]:
    if not candles or horizon_minutes <= 0:
        raise ValueError("Нужны свечи и положительный горизонт")

    interval = candles[-1].interval
    horizon_candles = max(1, round(horizon_minutes / interval))
    rows = []

    for index in range(MIN_CANDLES - 1, len(candles) - horizon_candles):
        prefix = candles[:index + 1]
        features = build_features(
            prefix, as_of_ms=prefix[-1].available_at_ms
        )
        future_close = candles[index + horizon_candles].close
        current_close = candles[index].close
        rows.append({
            "as_of_ms": prefix[-1].available_at_ms,
            "features": extract_feature_row(features),
            "label": 1 if future_close > current_close else 0,
        })

    return rows


def fit_and_compare_on_candles(
    candles: list[Candle],
    horizon_minutes: int = 240,
    train_ratio: float = 0.7,
) -> dict:
    if not 0.0 < train_ratio < 1.0:
        raise ValueError("Доля обучения должна быть между 0 и 1")

    rows = build_dataset(candles, horizon_minutes=horizon_minutes)

    if len(rows) < 4:
        raise ValueError("Слишком мало примеров для обучения")

    split = int(len(rows) * train_ratio)
    split = min(len(rows) - 1, max(1, split))
    train = rows[:split]
    test = rows[split:]
    report = fit_and_compare(
        [row["features"] for row in train],
        [row["label"] for row in train],
        [row["features"] for row in test],
        [row["label"] for row in test],
    )
    report.update({
        "samples": len(rows),
        "horizon_minutes": horizon_minutes,
        "first_as_of_ms": rows[0]["as_of_ms"],
        "last_as_of_ms": rows[-1]["as_of_ms"],
    })
    return report
