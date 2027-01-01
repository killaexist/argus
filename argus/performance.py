"""Расчёт результативности сделок, месячных итогов и калибровки."""

import random

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any


def money(value: Decimal) -> str:
    return f"{value:.8f}"


def trade_pnl(
    entry: Decimal,
    exit_price: Decimal,
    quantity: Decimal,
    direction: int,
    fee_rate: Decimal,
    slippage: Decimal,
    funding_rate: Decimal,
    opened_at_ms: int,
    closed_at_ms: int,
    spread: Decimal = Decimal(0),
) -> tuple[Decimal, Decimal, Decimal, Decimal]:

    gross = (exit_price - entry) * quantity * direction
    fees = (entry + exit_price) * quantity * (
        fee_rate + slippage + spread
    )
    elapsed_hours = max(closed_at_ms - opened_at_ms, 0) / 3_600_000
    periods = Decimal(str(elapsed_hours)) / Decimal(8)
    adverse = max(funding_rate * direction, Decimal(0))
    funding = adverse * periods * entry * quantity
    net = gross - fees - funding
    return gross, fees, funding, net


def summarize_trades(
    trades: list[dict],
    initial_equity: Decimal,
) -> dict:

    ordered = sorted(trades, key=lambda item: item["closed_at_ms"])
    count = len(ordered)
    wins = [t for t in ordered if Decimal(str(t["net_pnl"])) > 0]
    losses = [t for t in ordered if Decimal(str(t["net_pnl"])) < 0]
    net = sum((Decimal(str(t["net_pnl"])) for t in ordered), Decimal(0))
    profit = sum(
        (Decimal(str(t["net_pnl"])) for t in wins), Decimal(0)
    )
    loss = abs(sum(
        (Decimal(str(t["net_pnl"])) for t in losses), Decimal(0)
    ))
    fees = sum((Decimal(str(t.get("fees", 0))) for t in ordered), Decimal(0))
    funding = sum(
        (Decimal(str(t.get("funding", 0))) for t in ordered), Decimal(0)
    )
    spread_total = sum(
        (Decimal(str(t.get("spread_cost", 0))) for t in ordered), Decimal(0)
    )
    equity = initial_equity
    peak = max(initial_equity, Decimal(1))
    max_drawdown = Decimal(0)

    for trade in ordered:
        equity += Decimal(str(trade["net_pnl"]))
        peak = max(peak, equity)
        max_drawdown = max(max_drawdown, peak - equity)

    profit_factor = None

    if loss > 0:
        profit_factor = round(float(profit / loss), 4)

    win_rate = round(len(wins) / count * 100, 2) if count else 0.0
    avg = net / Decimal(count) if count else Decimal(0)
    drawdown_pct = (
        round(float(max_drawdown / peak * 100), 4) if peak > 0 else 0.0
    )

    return {
        "trades": count,
        "wins": len(wins),
        "losses": len(losses),
        "win_rate_percent": win_rate,
        "net_pnl": money(net),
        "gross_win": money(profit),
        "gross_loss": money(loss),
        "fees": money(fees),
        "spread": money(spread_total),
        "funding": money(funding),
        "avg_net_pnl": money(avg),
        "profit_factor": profit_factor,
        "max_drawdown": money(max_drawdown),
        "max_drawdown_percent": drawdown_pct,
        "ending_equity": money(initial_equity + net),
    }


def monthly_breakdown(
    trades: list[dict],
    initial_equity: Decimal,
) -> dict:

    months: dict[str, list[dict]] = {}

    for trade in trades:
        month = datetime.fromtimestamp(
            trade["closed_at_ms"] / 1000, tz=UTC
        ).strftime("%Y-%m")
        months.setdefault(month, []).append(trade)

    return {
        month: summarize_trades(items, initial_equity)
        for month, items in sorted(months.items())
    }


def calibration(
    trades: list[dict],
    min_samples: int = 10,
) -> dict:

    result: dict[str, Any] = {}

    for level in ("high", "medium", "low"):
        subset = [t for t in trades if t.get("confidence") == level]
        count = len(subset)
        summary = summarize_trades(subset, Decimal(1))

        item = {
            "trades": count,
            "win_rate_percent": summary["win_rate_percent"],
            "net_pnl": summary["net_pnl"],
            "avg_net_pnl": summary["avg_net_pnl"],
            "status": "ok",
        }

        if count == 0:
            item["status"] = "no_data"
        elif count < min_samples:
            item["status"] = "insufficient_data"

        result[level] = item

    rates = {
        level: result[level]["win_rate_percent"]
        for level in ("high", "medium", "low")
        if result[level]["status"] == "ok"
    }
    ordered = [
        rates[level] for level in ("high", "medium", "low")
        if level in rates
    ]

    result["calibrated"] = (
        len(ordered) == 3 and all(
            ordered[i] >= ordered[i + 1] for i in range(len(ordered) - 1)
        )
    )
    return result


def expected_value(
    p_win: Decimal | float,
    avg_win: Decimal | float,
    avg_loss: Decimal | float,
    costs: Decimal | float,
) -> Decimal:
    """EV = p_win * avg_win - (1 - p_win) * avg_loss - costs."""
    values = [
        Decimal(str(value))
        for value in (p_win, avg_win, avg_loss, costs)
    ]

    if not all(value.is_finite() for value in values):
        raise ValueError("Некорректные значения EV")

    probability, win, loss, cost = values

    if not 0 <= probability <= 1 or win < 0 or loss < 0 or cost < 0:
        raise ValueError("Некорректные значения EV")

    return probability * win - (Decimal(1) - probability) * loss - cost


def _percentile(values: list[Decimal], fraction: float) -> Decimal:
    if not values:
        return Decimal(0)

    ordered = sorted(values)
    index = round((len(ordered) - 1) * fraction)
    return ordered[index]


def monte_carlo(
    trades: list[dict],
    initial_equity: Decimal,
    simulations: int = 200,
    seed: int = 42,
) -> dict:
    if simulations <= 0:
        raise ValueError("Число симуляций должно быть положительным")

    pnls = [Decimal(str(trade["net_pnl"])) for trade in trades]

    if not pnls:
        return {
            "simulations": simulations,
            "seed": seed,
            "trades_per_sim": 0,
            "net_pnl": {"p05": "0.00000000", "p50": "0.00000000",
                        "p95": "0.00000000"},
            "ending_equity": {
                "p05": money(initial_equity),
                "p50": money(initial_equity),
                "p95": money(initial_equity),
            },
            "max_drawdown": {
                "p05": "0.00000000", "p50": "0.00000000",
                "p95": "0.00000000",
            },
            "loss_probability": 0.0,
        }

    generator = random.Random(seed)
    net_values = []
    drawdowns = []
    loss_count = 0

    for _ in range(simulations):
        sampled = [
            pnls[generator.randrange(len(pnls))]
            for _ in range(len(pnls))
        ]
        equity = initial_equity
        peak = initial_equity
        drawdown = Decimal(0)
        net = Decimal(0)

        for pnl in sampled:
            net += pnl
            equity += pnl
            peak = max(peak, equity)
            drawdown = max(drawdown, peak - equity)

        net_values.append(net)
        drawdowns.append(drawdown)

        if net < 0:
            loss_count += 1

    def percentiles(values: list[Decimal], prefix: str = "p") -> dict:
        return {
            f"{prefix}05": money(_percentile(values, 0.05)),
            f"{prefix}50": money(_percentile(values, 0.50)),
            f"{prefix}95": money(_percentile(values, 0.95)),
        }

    return {
        "simulations": simulations,
        "seed": seed,
        "trades_per_sim": len(pnls),
        "net_pnl": {
            "p05": percentiles(net_values)["p05"],
            "p50": percentiles(net_values)["p50"],
            "p95": percentiles(net_values)["p95"],
        },
        "ending_equity": percentiles(
            [initial_equity + value for value in net_values],
            prefix="p",
        ),
        "max_drawdown": percentiles(drawdowns),
        "loss_probability": round(loss_count / simulations, 4),
    }


def stress_test(
    trades: list[dict],
    initial_equity: Decimal,
) -> dict:
    def values(trade: dict) -> tuple[Decimal, Decimal, Decimal, Decimal]:
        gross = Decimal(str(trade.get("gross_pnl", trade["net_pnl"])))
        fees = Decimal(str(trade.get("fees", 0)))
        funding = Decimal(str(trade.get("funding", 0)))
        net = Decimal(str(trade["net_pnl"]))
        return gross, fees, funding, net

    scenarios: dict[str, list[dict]] = {
        "double_costs": [],
        "triple_costs": [],
        "wins_reversed": [],
        "gap_shock_10_percent": [],
    }

    for trade in trades:
        gross, fees, funding, net = values(trade)
        entry = Decimal(str(trade.get("entry", 0)))
        quantity = Decimal(str(trade.get("quantity", 0)))

        for name, new_net in (
            ("double_costs", gross - fees * 2 - funding),
            ("triple_costs", gross - fees * 3 - funding),
            (
                "wins_reversed",
                -abs(gross) - fees - funding if gross > 0
                else net,
            ),
            (
                "gap_shock_10_percent",
                net - entry * quantity * Decimal("0.1"),
            ),
        ):
            copy = dict(trade)
            copy["net_pnl"] = new_net
            scenarios[name].append(copy)

    return {
        name: summarize_trades(items, initial_equity)
        for name, items in scenarios.items()
    }
