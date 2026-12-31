"""Формирование отчётов и контекстных пакетов."""

import json
from datetime import UTC, datetime
from pathlib import Path


def _iso(timestamp_ms: int) -> str:
    return datetime.fromtimestamp(
        timestamp_ms / 1000,
        tz=UTC,
    ).isoformat()


def serialize_external(external: dict | None) -> dict:
    external = external or {}

    return {
        "news": [
            {
                "source": item.source,
                "title": item.title,
                "link": item.link,
                "summary": item.summary,
                "published_at": _iso(item.published_at_ms),
            }
            for item in external.get("news", [])
        ],
        "currencies": [
            {
                "base": item.base,
                "quote": item.quote,
                "rate": str(item.rate),
                "source": item.source,
                "updated_at": _iso(item.timestamp_ms),
            }
            for item in external.get("currencies", [])
        ],
        "indices": [
            {
                "symbol": item.symbol,
                "name": item.name,
                "price": str(item.price),
                "change_percent": item.change_percent,
                "source": item.source,
                "as_of": item.as_of,
            }
            for item in external.get("indices", [])
        ],
    }


def _cell(value: object) -> str:
    return str(value).replace("|", "/").replace("\n", " ")


def export_report(
    results: list[dict],
    errors: list[dict],
    directory: str,
    external: dict | None = None,
    agents: dict | None = None,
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

        for role in ("analyst", "critic", "verifier"):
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
                "| Дней | Уверенность | Риск | Кол-во | R:R |",
                "|---|---|---|---:|---:|---:|---:|---|---:|---:|",
            ])

            for item in signals:
                risk = item.get("risk", {})
                lines.append(
                    f"| {item['category']} | {item['symbol']} "
                    f"| {item['side']} | {item['entry']} "
                    f"| {item['stop']} | {item['target']} "
                    f"| {item['horizon_days']} | {item['confidence']} "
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
