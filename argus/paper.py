"""Paper trading: виртуальные позиции, исполнение на свечах и отчёты."""

import time

from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

from .intents import (
    recheck_signal_risk,
    register_order_intent,
    risk_to_dict,
)
from .kill_switch import entry_block_reason
from .performance import (
    calibration,
    monthly_breakdown,
    summarize_trades,
    trade_pnl,
)
from .policy import is_tradable
from .risk import AccountState, RiskLimits


DAY_MS = 86_400_000

DECIMAL_FIELDS = (
    "entry", "stop", "target", "quantity", "funding_rate",
    "fee_rate", "slippage", "exit_price", "gross_pnl",
    "fees", "funding", "net_pnl",
)


def _row_to_dict(cursor, row) -> dict:
    names = [column[0] for column in cursor.description]
    item = dict(zip(names, row, strict=True))

    for field in DECIMAL_FIELDS:
        if item.get(field) is not None:
            item[field] = Decimal(str(item[field]))

    return item


class PaperEngine:

    def __init__(self, storage, config: dict, now_ms: int | None = None):
        self.storage = storage
        self.connection = storage.connection
        self.config = config
        self.paper_config = config.get("paper", {})
        self.limits = RiskLimits.from_config(config.get("risk", {}))
        self.initial_equity = Decimal(
            str(config.get("paper_equity", 1000))
        )
        now_ms = now_ms if now_ms is not None else int(time.time() * 1000)
        self.connection.execute("""
            INSERT INTO paper_account (id, initial_equity, created_at_ms)
            VALUES (1, ?, ?)
            ON CONFLICT (id) DO NOTHING
        """, (str(self.initial_equity), now_ms))
        self.connection.commit()

    def _all_positions(self, statuses: tuple | None = None) -> list[dict]:
        query = "SELECT * FROM paper_positions"
        params = ()

        if statuses:
            marks = ",".join("?" for _ in statuses)
            query += f" WHERE status IN ({marks})"
            params = statuses

        cursor = self.connection.execute(
            query + " ORDER BY id", params
        )
        rows = cursor.fetchall()
        return [_row_to_dict(cursor, row) for row in rows]

    def _update(self, position_id: int, fields: dict) -> None:
        values = []

        for value in fields.values():
            values.append(str(value) if isinstance(value, Decimal) else value)

        assignments = ", ".join(f"{key} = ?" for key in fields)
        values.append(position_id)

        with self.connection:
            self.connection.execute(
                f"UPDATE paper_positions SET {assignments} WHERE id = ?",
                values,
            )

    def register_signal(self, signal: dict, now_ms: int) -> int | None:
        if not signal.get("executable"):
            return None

        if not is_tradable(
            signal.get("symbol"),
            signal.get("category"),
            signal.get("side"),
        ):
            return None

        active = self.connection.execute("""
            SELECT COUNT(*) FROM paper_positions
            WHERE symbol = ? AND category = ?
            AND status IN ('pending', 'open')
        """, (signal["symbol"], signal["category"])).fetchone()[0]

        if active:
            return None

        category = signal["category"]

        if entry_block_reason(self.storage):
            return None

        intent, created = register_order_intent(
            self.storage, signal, "paper", now_ms
        )

        if not created:
            return None

        try:
            checked = recheck_signal_risk(
                signal, self.account_state(now_ms), self.limits
            )
        except Exception as error:
            self.storage.update_order_intent(
                intent["intent_id"],
                updated_at_ms=now_ms,
                status="rejected",
                error=f"Ошибка риск-движка: {error}",
            )
            return None

        checked_dict = risk_to_dict(checked)
        self.storage.save_risk_check(
            intent["intent_id"], now_ms, checked_dict,
            stage="preexecute",
        )

        if not checked.approved:
            self.storage.update_order_intent(
                intent["intent_id"],
                updated_at_ms=now_ms,
                status="rejected",
                error="; ".join(checked.reasons),
            )
            return None

        quantity = checked.quantity

        if quantity <= 0:
            self.storage.update_order_intent(
                intent["intent_id"],
                updated_at_ms=now_ms,
                status="rejected",
                error="Нулевой размер позиции",
            )
            return None

        fee_rate = (
            self.limits.spot_fee
            if category == "spot"
            else self.limits.linear_fee
        )
        cursor = self.connection.execute("""
            INSERT INTO paper_positions (
                created_at_ms, symbol, category, side, confidence,
                entry, stop, target, quantity,
                horizon_days, horizon_minutes, intent_id,
                funding_rate, fee_rate, slippage, status
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending')
        """, (
            now_ms,
            signal["symbol"],
            category,
            signal["side"],
            signal["confidence"],
            str(signal["entry"]),
            str(signal["stop"]),
            str(signal["target"]),
            str(quantity),
            max(1, (int(signal["horizon_minutes"]) + 1439) // 1440),
            int(signal["horizon_minutes"]),
            intent["intent_id"],
            str(signal.get("funding_rate", "0")),
            str(fee_rate),
            str(self.limits.slippage),
        ))
        self.connection.commit()
        position_id = cursor.lastrowid
        self.storage.update_order_intent(
            intent["intent_id"],
            updated_at_ms=now_ms,
            status="open",
            position_id=position_id,
        )
        return position_id

    @staticmethod
    def _exit_level(position: dict, candle, interval_ms: int):
        direction = 1 if position["side"] == "buy" else -1
        stop = position["stop"]
        target = position["target"]

        if direction > 0:
            if candle.low <= stop:
                return min(candle.open, stop), "stop", (
                    candle.timestamp_ms + interval_ms
                )
            if candle.high >= target:
                return target, "target", (
                    candle.timestamp_ms + interval_ms
                )
        else:
            if candle.high >= stop:
                return max(candle.open, stop), "stop", (
                    candle.timestamp_ms + interval_ms
                )
            if candle.low <= target:
                return target, "target", (
                    candle.timestamp_ms + interval_ms
                )

        deadline = (
            position["opened_at_ms"]
            + position["horizon_minutes"] * 60_000
        )
        closed_ms = candle.timestamp_ms + interval_ms

        if closed_ms >= deadline:
            return candle.close, "horizon", closed_ms

        return None

    @staticmethod
    def _fill_price(position: dict, candle):
        entry = position["entry"]

        if position["side"] == "buy":
            if candle.low <= entry:
                return min(candle.open, entry)
        else:
            if candle.high >= entry:
                return max(candle.open, entry)

        return None

    def _close(
        self,
        position: dict,
        exit_price: Decimal,
        reason: str,
        closed_ms: int,
    ) -> None:
        direction = 1 if position["side"] == "buy" else -1
        gross, fees, funding, net = trade_pnl(
            position["entry"],
            exit_price,
            position["quantity"],
            direction,
            position["fee_rate"],
            position["slippage"],
            position["funding_rate"],
            position["opened_at_ms"],
            closed_ms,
        )
        fields = {
            "status": "closed",
            "closed_at_ms": closed_ms,
            "exit_price": exit_price,
            "close_reason": reason,
            "gross_pnl": gross,
            "fees": fees,
            "funding": funding,
            "net_pnl": net,
        }
        position.update(fields)
        self._update(position["id"], fields)

        if position.get("intent_id"):
            self.storage.update_order_intent(
                position["intent_id"],
                updated_at_ms=closed_ms,
                status="closed",
                position_id=position["id"],
            )

    def _advance(self, position: dict, candles: list, now_ms: int) -> None:
        interval_ms = candles[0].interval * 60_000
        ttl_ms = int(self.paper_config.get("pending_ttl_hours", 48)) * 3_600_000
        original_status = position["status"]
        just_filled = False

        for candle in candles:
            if position["status"] == "pending":
                if candle.timestamp_ms < position["created_at_ms"]:
                    continue

                if candle.timestamp_ms >= position["created_at_ms"] + ttl_ms:
                    break

                fill = self._fill_price(position, candle)

                if fill is None:
                    continue

                opened_ms = candle.timestamp_ms + interval_ms
                fields = {
                    "status": "open",
                    "opened_at_ms": opened_ms,
                    "entry": fill,
                }
                position.update(fields)
                self._update(position["id"], fields)
                just_filled = True

                if position.get("intent_id"):
                    self.storage.update_order_intent(
                        position["intent_id"],
                        updated_at_ms=opened_ms,
                        status="open",
                        position_id=position["id"],
                    )

            if position["status"] != "open":
                continue

            if (
                original_status == "open"
                and not just_filled
                and candle.timestamp_ms + interval_ms
                <= position["opened_at_ms"]
            ):
                continue

            just_filled = False
            exit_data = self._exit_level(position, candle, interval_ms)

            if exit_data:
                self._close(position, *exit_data)
                return

        if (
            position["status"] == "pending"
            and now_ms - position["created_at_ms"] > ttl_ms
        ):
            fields = {
                "status": "expired",
                "closed_at_ms": now_ms,
                "close_reason": "expired",
            }
            position.update(fields)
            self._update(position["id"], fields)

            if position.get("intent_id"):
                self.storage.update_order_intent(
                    position["intent_id"],
                    updated_at_ms=now_ms,
                    status="expired",
                    position_id=position["id"],
                )

    def update_positions(self, now_ms: int) -> None:
        interval = int(
            self.paper_config.get("evaluation_interval_minutes", 60)
        )
        limit = int(self.paper_config.get("evaluation_limit", 500))
        cache = {}

        for position in self._all_positions(("pending", "open")):
            key = (
                position["symbol"],
                position["category"],
                interval,
            )

            if key not in cache:
                cache[key] = self.storage.load(
                    position["symbol"],
                    interval,
                    limit,
                    position["category"],
                )

            candles = cache[key]

            if candles:
                self._advance(position, candles, now_ms)

    def account_state(self, now_ms: int) -> AccountState:
        initial = Decimal(self.connection.execute(
            "SELECT initial_equity FROM paper_account WHERE id = 1"
        ).fetchone()[0])
        positions = self._all_positions()
        closed = [p for p in positions if p["status"] == "closed"]
        realized = sum(
            (p["net_pnl"] for p in closed), Decimal(0)
        )
        moment = datetime.fromtimestamp(now_ms / 1000, tz=UTC)
        day_start = int(moment.replace(
            hour=0, minute=0, second=0, microsecond=0
        ).timestamp() * 1000)
        month_start = int(moment.replace(
            day=1, hour=0, minute=0, second=0, microsecond=0
        ).timestamp() * 1000)
        daily = sum((
            p["net_pnl"] for p in closed
            if p["closed_at_ms"] and p["closed_at_ms"] >= day_start
        ), Decimal(0))
        monthly = sum((
            p["net_pnl"] for p in closed
            if p["closed_at_ms"] and p["closed_at_ms"] >= month_start
        ), Decimal(0))
        reserved = [
            p for p in positions if p["status"] in ("open", "pending")
        ]
        exposure = sum(
            (p["entry"] * p["quantity"] for p in reserved), Decimal(0)
        )

        return AccountState(
            equity=max(initial + realized, Decimal(0)),
            exposure=exposure,
            open_positions=len(reserved),
            daily_pnl=daily,
            monthly_pnl=monthly,
        )

    def report(self, now_ms: int) -> dict:
        initial = Decimal(self.connection.execute(
            "SELECT initial_equity FROM paper_account WHERE id = 1"
        ).fetchone()[0])
        positions = self._all_positions()
        closed = [
            self._public(item)
            for item in positions if item["status"] == "closed"
        ]
        active = [
            self._public(item)
            for item in positions
            if item["status"] in ("pending", "open")
        ]
        state = self.account_state(now_ms)
        min_samples = int(
            self.paper_config.get("min_calibration_samples", 10)
        )
        realized = state.equity - initial

        return {
            "initial_equity": str(initial),
            "account": {
                "equity": str(state.equity),
                "realized_pnl": str(realized),
                "exposure": str(state.exposure),
                "open_positions": sum(
                    1 for item in active if item["status"] == "open"
                ),
                "pending_orders": sum(
                    1 for item in active if item["status"] == "pending"
                ),
                "daily_pnl": str(state.daily_pnl),
                "monthly_pnl": str(state.monthly_pnl),
            },
            "summary": summarize_trades(closed, initial),
            "monthly": monthly_breakdown(closed, initial),
            "calibration": calibration(closed, min_samples),
            "active": active,
            "trades": closed,
        }

    @staticmethod
    def _public(position: dict) -> dict:
        result = {}

        for key, value in position.items():
            result[key] = str(value) if isinstance(value, Decimal) else value

        return result


def write_monthly_reports(
    directory: str,
    trades: list[dict],
    initial_equity: Decimal,
    min_samples: int = 10,
    now_ms: int | None = None,
) -> list[Path]:

    folder = Path(directory)
    folder.mkdir(parents=True, exist_ok=True)
    months: dict[str, list[dict]] = {}

    for trade in trades:
        if not trade.get("closed_at_ms"):
            continue

        month = datetime.fromtimestamp(
            trade["closed_at_ms"] / 1000, tz=UTC
        ).strftime("%Y-%m")
        months.setdefault(month, []).append(trade)

    if now_ms is not None:
        current = datetime.fromtimestamp(
            now_ms / 1000, tz=UTC
        ).strftime("%Y-%m")
        months.setdefault(current, [])

    paths = []

    for month, items in sorted(months.items()):
        summary = summarize_trades(items, initial_equity)
        calibration_data = calibration(items, min_samples)
        lines = [
            f"# ARGUS CORE — Paper Trading {month}",
            "",
            "| Метрика | Значение |",
            "|---|---:|",
            f"| Сделок | {summary['trades']} |",
            f"| Win rate % | {summary['win_rate_percent']} |",
            f"| Чистый результат | {summary['net_pnl']} |",
            f"| Комиссии и проскальзывание | {summary['fees']} |",
            f"| Funding | {summary['funding']} |",
            f"| Profit factor | {summary['profit_factor']} |",
            f"| Макс. просадка | {summary['max_drawdown']} |",
            "",
            "## Калибровка уверенности",
            "",
            "| Уровень | Сделок | Win rate % | Средний PnL | Статус |",
            "|---|---:|---:|---:|---|",
        ]

        for level in ("high", "medium", "low"):
            item = calibration_data[level]
            lines.append(
                f"| {level} | {item['trades']} "
                f"| {item['win_rate_percent']} "
                f"| {item['avg_net_pnl']} | {item['status']} |"
            )

        lines.append("")
        lines.append(
            "Калибровка: "
            + ("согласована" if calibration_data["calibrated"]
               else "требует проверки")
        )
        path = folder / f"paper_monthly_{month}.md"
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        paths.append(path)

    return paths
