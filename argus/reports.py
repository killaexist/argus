"""Формирование отчётов и контекстных пакетов."""

import json

from datetime import UTC, datetime
from pathlib import Path


def _iso(timestamp_ms: int) -> str:
    return datetime.fromtimestamp(
        timestamp_ms / 1000,
        tz=UTC,
    ).isoformat()


def serialize_external(
    external: dict | None,
    include_frozen: bool = True,
) -> dict:
    external = external or {}
    payload = {
        "news": [
            {
                "source": item.source,
                "title": item.title,
                "link": item.link,
                "summary": item.summary,
                "published_at": _iso(item.published_at_ms),
                "source_type": item.source_type,
                "source_reliability": item.source_reliability,
                "verified": item.verified,
            }
            for item in external.get("news", [])
        ],
    }

    if not include_frozen:
        return payload

    payload["currencies"] = [
        {
            "base": item.base,
            "quote": item.quote,
            "rate": str(item.rate),
            "source": item.source,
            "updated_at": _iso(item.timestamp_ms),
        }
        for item in external.get("currencies", [])
    ]
    payload["indices"] = [
        {
            "symbol": item.symbol,
            "name": item.name,
            "price": str(item.price),
            "change_percent": item.change_percent,
            "source": item.source,
            "as_of": item.as_of,
        }
        for item in external.get("indices", [])
    ]
    return payload


def _cell(value: object) -> str:
    return str(value).replace("|", "/").replace("\n", " ")


def _append_summary(lines: list[str], summary: dict) -> None:
    lines.extend([
        "",
        "| Метрика | Значение |",
        "|---|---:|",
        f"| Сделок | {summary.get('trades', 0)} |",
        f"| Win rate % | {summary.get('win_rate_percent', 0)} |",
        f"| Чистый PnL | {summary.get('net_pnl', '0')} |",
        f"| Комиссии и проскальзывание | {summary.get('fees', '0')} |",
        f"| Funding | {summary.get('funding', '0')} |",
        f"| Profit factor | {summary.get('profit_factor')} |",
        f"| Макс. просадка | {summary.get('max_drawdown', '0')} "
        f"({summary.get('max_drawdown_percent', 0)}%) |",
        f"| Итоговый капитал | {summary.get('ending_equity', '0')} |",
    ])


def _append_monthly(lines: list[str], monthly: dict) -> None:
    if not monthly:
        return

    lines.extend([
        "",
        "| Месяц | Сделок | Win rate % | Чистый PnL | Просадка % |",
        "|---|---:|---:|---:|---:|",
    ])

    for month, item in monthly.items():
        lines.append(
            f"| {month} | {item['trades']} "
            f"| {item['win_rate_percent']} | {item['net_pnl']} "
            f"| {item['max_drawdown_percent']} |"
        )


def _append_calibration(lines: list[str], data: dict) -> None:
    if not data:
        return

    lines.extend([
        "",
        "| Уверенность | Сделок | Win rate % | Средний PnL | Статус |",
        "|---|---:|---:|---:|---|",
    ])

    for level in ("high", "medium", "low"):
        item = data.get(level)

        if not item:
            continue

        lines.append(
            f"| {level} | {item['trades']} "
            f"| {item['win_rate_percent']} | {item['avg_net_pnl']} "
            f"| {item['status']} |"
        )

    lines.append("")
    lines.append(
        "Калибровка: "
        + ("согласована" if data.get("calibrated")
           else "недостаточно данных или требует проверки")
    )


def _append_paper(lines: list[str], paper: dict) -> None:
    account = paper.get("account", {})
    lines.extend([
        "",
        "## Paper Trading",
        "",
        f"Капитал: {account.get('equity', '0')} "
        f"(начальный {paper.get('initial_equity', '0')}), "
        f"реализованный PnL: {account.get('realized_pnl', '0')}, "
        f"экспозиция: {account.get('exposure', '0')}.",
    ])
    _append_summary(lines, paper.get("summary", {}))
    active = paper.get("active", [])

    if active:
        lines.extend([
            "",
            "### Активные позиции и заявки",
            "",
            "| Статус | Рынок | Актив | Направление | Вход | Стоп "
            "| Цель | Кол-во | Уверенность |",
            "|---|---|---|---|---:|---:|---:|---:|---|",
        ])

        for item in active:
            lines.append(
                f"| {item['status']} | {item['category']} "
                f"| {item['symbol']} | {item['side']} "
                f"| {item['entry']} | {item['stop']} "
                f"| {item['target']} | {item['quantity']} "
                f"| {item['confidence']} |"
            )

    _append_monthly(lines, paper.get("monthly", {}))
    _append_calibration(lines, paper.get("calibration", {}))


def _append_backtest(lines: list[str], backtest: dict) -> None:
    lines.extend([
        "",
        "## Бэктест",
        "",
        f"Интервал: {backtest.get('interval_minutes')} мин, "
        f"инструменты: {', '.join(backtest.get('symbols', []))}.",
        "",
        "Детерминированная трендовая стратегия. Прошлые результаты "
        "не гарантируют будущую прибыль.",
    ])
    _append_summary(lines, backtest.get("summary", {}))
    _append_monthly(lines, backtest.get("monthly", {}))
    _append_calibration(lines, backtest.get("calibration", {}))


def export_report(
    results: list[dict],
    errors: list[dict],
    directory: str,
    external: dict | None = None,
    agents: dict | None = None,
    paper: dict | None = None,
    backtest: dict | None = None,
    testnet_executions: list[dict] | None = None,
    quality: dict | None = None,
) -> tuple[Path, Path]:

    folder = Path(directory)
    folder.mkdir(parents=True, exist_ok=True)

    now = datetime.now(UTC)
    stamp = now.strftime("%Y%m%dT%H%M%S%fZ")

    json_file = folder / f"market_{stamp}.json"
    md_file = folder / f"market_{stamp}.md"

    external_payload = serialize_external(external)

    payload = {
        "project": "ARGUS CORE",
        "generated_at": now.isoformat(),
        "mode": "research_only",
        "results": results,
        "external": external_payload,
        "agents": agents or {},
        "paper": paper or {},
        "backtest": backtest or {},
        "testnet_executions": testnet_executions or [],
        "quality": quality or {},
        "errors": errors,
    }

    json_file.write_text(
        json.dumps(
            payload,
            indent=2,
            ensure_ascii=False,
            allow_nan=False,
        ),
        encoding="utf-8",
    )

    lines = [
        "# ARGUS CORE — Market Report",
        "",
        f"Сформирован: {now.isoformat()}",
        "",
        "Режим: исследование рынка, без исполнения сделок.",
        "",
        "| Рынок | Актив | Цена закрытия | Изменение % | RVOL "
        "| Волатильность % | Funding | OI Δ % |",
        "|---|---|---:|---:|---:|---:|---:|---:|",
    ]

    for item in results:
        lines.append(
            f"| {item.get('category', 'spot')} "
            f"| {item['symbol']} "
            f"| {item['last_close']} "
            f"| {item['change_percent']} "
            f"| {item['relative_volume_20']} "
            f"| {item['volatility_20_percent']} "
            f"| {item.get('funding_rate_last', '-')} "
            f"| {item.get('open_interest_change_percent', '-')} |"
        )

    lines.extend([
        "",
        "## Признаки по таймфреймам",
        "",
        "| Рынок | Актив | ТФ, мин | Тренд | RSI 14 | ATR % |",
        "|---|---|---:|---|---:|---:|",
    ])

    for item in results:
        for interval, data in item.get("features", {}).items():
            lines.append(
                f"| {item.get('category', 'spot')} | {item['symbol']} "
                f"| {interval} | {data['trend']} "
                f"| {data['rsi_14']} | {data['atr_percent']} |"
            )

    agents_data = agents or {}
    signals = agents_data.get("signals", [])

    if agents_data:
        lines.extend([
            "",
            "## Сигналы ИИ-агентов",
            "",
        ])

        for role in (
            "macro", "news", "technical", "quant",
            "critic", "aggregator",
        ):
            block = agents_data.get(role)
            summary = block.get("summary") if isinstance(block, dict) else None

            if summary:
                lines.append(f"- **{role}**: {_cell(summary)}")

        if not signals:
            lines.extend(["", "Сделок не предложено."])
        else:
            lines.extend([
                "",
                "| Рынок | Актив | Направление | Вход | Стоп | Цель "
                "| Минут | Уверенность | Риск | Кол-во | R:R |",
                "|---|---|---|---:|---:|---:|---:|---|---:|---:|",
            ])

            for item in signals:
                risk = item.get("risk", {})
                lines.append(
                    f"| {item['category']} | {item['symbol']} "
                    f"| {item['side']} | {item['entry']} "
                    f"| {item['stop']} | {item['target']} "
                    f"| {item['horizon_minutes']} | {item['confidence']} "
                    f"| {'да' if risk.get('approved') else 'нет'} "
                    f"| {risk.get('quantity', '-')} "
                    f"| {risk.get('reward_risk', '-')} |"
                )

            for item in signals:
                if item.get("rationale"):
                    lines.append(
                        f"- {item['symbol']} ({item['side']}): "
                        f"{_cell(item['rationale'])}"
                    )

    if paper:
        _append_paper(lines, paper)

    if backtest:
        _append_backtest(lines, backtest)

    if quality:
        lines.extend([
            "",
            "## Качество данных",
            "",
            f"Пропуски: {len(quality.get('gaps', []))}, "
            f"выбросы: {len(quality.get('outliers', []))}, "
            f"устаревшие: {len(quality.get('stale', []))}.",
        ])

        news_quality = quality.get("news", {})

        if news_quality:
            lines.append(
                f"Новости: статей {news_quality.get('articles', 0)}, "
                f"кластеров {news_quality.get('clusters', 0)}, "
                "перепечаток свёрнуто "
                f"{news_quality.get('reprints_collapsed', 0)}."
            )

    if testnet_executions:
        lines.extend([
            "",
            "## Bybit Testnet",
            "",
        ])

        for item in testnet_executions:
            order = item.get("order", {})
            lines.append(
                f"- {item.get('status')}: {item.get('category')} "
                f"{item.get('symbol')} {order.get('side', item.get('side'))} "
                f"qty={order.get('qty', '-')} "
                f"price={order.get('price', '-')} "
                f"orderId={item.get('orderId', '-')} "
                f"{item.get('error', '')}"
            )

    news = external_payload["news"]

    if news:
        lines.extend(["", "## Новости", ""])

        for item in news:
            line = (
                f"- [{item['source']}] {_cell(item['title'])} "
                f"({item['published_at']})"
            )

            if item["summary"]:
                line += f" — {_cell(item['summary'])}"

            if item["link"]:
                line += f" {item['link']}"

            lines.append(line)

    currencies = external_payload["currencies"]

    if currencies:
        lines.extend([
            "",
            "## Курсы валют",
            "",
            "| База | Валюта | Курс | Источник | Обновлён |",
            "|---|---|---:|---|---|",
        ])

        for item in currencies:
            lines.append(
                f"| {item['base']} | {item['quote']} "
                f"| {item['rate']} | {item['source']} "
                f"| {item['updated_at']} |"
            )

    indices = external_payload["indices"]

    if indices:
        lines.extend([
            "",
            "## Фондовые индексы",
            "",
            "| Тикер | Индекс | Значение | Изменение % | Дата |",
            "|---|---|---:|---:|---|",
        ])

        for item in indices:
            lines.append(
                f"| {item['symbol']} | {_cell(item['name'])} "
                f"| {item['price']} | {item['change_percent']} "
                f"| {item['as_of']} |"
            )

    lines.extend([
        "",
        "## Время последней закрытой свечи",
        "",
    ])

    for item in results:
        lines.append(
            f"- {item.get('category', 'spot')} {item['symbol']}: "
            f"{item['last_closed_at']}"
        )

    if errors:
        lines.extend(["", "## Ошибки", ""])

        for error in errors:
            lines.append(
                f"- {error.get('category', 'spot')} "
                f"{error['symbol']}: {error['error']}"
            )

    lines.extend([
        "",
        "## Задача для аналитического ИИ",
        "",
        "Проанализируй доступные наблюдения.",
        "Отдели измеренные показатели от гипотез.",
        "Укажи противоречия и недостаточность данных.",
        "Предложи проверяемые исследовательские гипотезы.",
        "Не придумывай отсутствующие рыночные показатели.",
    ])

    md_file.write_text(
        "\n".join(lines) + "\n",
        encoding="utf-8",
    )

    return json_file, md_file
