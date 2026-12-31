"""Формирование отчётов и контекстных пакетов."""

import json
from datetime import datetime, UTC
from pathlib import Path


def export_report(
    results: list[dict],
    errors: list[dict],
    directory: str,
) -> tuple[Path, Path]:

    folder = Path(directory)
    folder.mkdir(parents=True, exist_ok=True)

    now = datetime.now(UTC)
    stamp = now.strftime("%Y%m%dT%H%M%S%fZ")

    json_file = folder / f"market_{stamp}.json"
    md_file = folder / f"market_{stamp}.md"

    payload = {
        "project": "ARGUS CORE",
        "generated_at": now.isoformat(),
        "mode": "research_only",
        "results": results,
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
