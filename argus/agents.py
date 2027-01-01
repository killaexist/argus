"""Конвейер внутренних ИИ-агентов через Mozg CLI."""

import json
import subprocess
import tempfile

from decimal import Decimal
from typing import Any

from .isolation import agent_environment
from .policy import is_active, is_tradable
from .reports import serialize_external
from .risk import AccountState, RiskLimits, TradeIdea, evaluate


CONFIDENCE_LEVELS = ("high", "medium", "low")


class MozgClient:

    def __init__(self, timeout: int = 180):
        self.timeout = timeout

    def run(self, model: str, prompt: str) -> dict:

        try:
            with tempfile.TemporaryDirectory(prefix="argus-agent-") as workdir:
                process = subprocess.run(
                    [
                        "mozg", "run",
                        "--format", "json",
                        "--pure",
                        "--dir", workdir,
                        "-m", model,
                        "--no-stdin",
                        prompt,
                    ],
                    capture_output=True,
                    text=True,
                    timeout=self.timeout,
                    cwd=workdir,
                    env=agent_environment(),
                    stdin=subprocess.DEVNULL,
                )
        except FileNotFoundError as error:
            raise RuntimeError("mozg CLI не найден в PATH") from error
        except subprocess.TimeoutExpired as error:
            raise RuntimeError(
                f"Таймаут агента {model} ({self.timeout} с)"
            ) from error

        if process.returncode != 0:
            detail = (process.stderr or process.stdout).strip()[-500:]
            raise RuntimeError(
                f"mozg run завершился с кодом {process.returncode}: {detail}"
            )

        return parse_json_response(extract_text(process.stdout))


def extract_text(stdout: str) -> str:
    chunks = []

    for line in stdout.splitlines():
        line = line.strip()

        if not line:
            continue

        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue

        if event.get("type") == "text":
            chunks.append(event.get("part", {}).get("text", ""))

    if not chunks:
        raise RuntimeError("Mozg не вернул текстовый ответ")

    return "".join(chunks)


def parse_json_response(text: str) -> dict:
    text = text.strip()
    decoder = json.JSONDecoder()

    for index, char in enumerate(text):
        if char != "{":
            continue

        try:
            value, _ = decoder.raw_decode(text[index:])
        except json.JSONDecodeError:
            continue

        if isinstance(value, dict):
            return value

    raise RuntimeError("Ответ агента не является JSON-объектом")


def _snapshot(context: dict) -> str:
    return json.dumps(context, ensure_ascii=False, indent=1)


def analyst_prompt(context: dict, max_proposals: int) -> str:
    return f"""Ты — Аналитик ARGUS CORE. Не вызывай инструменты, не читай файлы.
Оцени только переданные наблюдения и предложи до {max_proposals} идей сделок.

Правила: только spot buy по BTCUSDT, ETHUSDT, SOLUSDT, горизонт 4 часа (240 минут).
Деривативы (linear, funding, open interest), курсы валют и индексы заморожены
и в решения не входят. Уровни входа, стопа и цели рассчитывай от последней
цены и ATR из данных; не выдумывай отсутствующие факты. Комиссии,
проскальзывание и лимиты риска указаны в блоке risk. Учитывай волатильность.
Если данных мало, верни пустой список.
Уровни уверенности: high, medium, low. Не обещай доходность.

Данные:
{_snapshot(context)}

Верни строго JSON без markdown:
{{"summary": "краткий вывод", "proposals": [{{"symbol": "BTCUSDT",
"category": "spot", "side": "buy", "entry": 0, "stop": 0, "target": 0,
"horizon_minutes": 240, "confidence": "medium", "rationale": "почему",
"risks": ["риск"]}}]}}"""


def critic_prompt(context: dict, analyst: dict) -> str:
    return f"""Ты — Критик и риск-менеджер ARGUS CORE. Не вызывай инструменты.
Перепроверь предложения Аналитика: ищи ошибки входа/стопа/цели, слабую опору
на данные, противоречия между рынками, новостями и признаками, недооценку
комиссий и проскальзывания, завышенную уверенность.

Данные:
{_snapshot(context)}

Предложения Аналитика:
{json.dumps(analyst, ensure_ascii=False, indent=1)}

Верни строго JSON без markdown:
{{"summary": "вывод", "reviews": [{{"symbol": "BTCUSDT",
"category": "spot", "side": "buy", "verdict": "approve|reject|revise",
"confidence": "high|medium|low", "issues": ["проблема"],
"comment": "обоснование"}}]}}"""


def verifier_prompt(context: dict, analyst: dict, critic: dict) -> str:
    return f"""Ты — Проверяющий ARGUS CORE. Не вызывай инструменты.
Сверь предложения Аналитика с замечаниями Критика и данными. Прими финальное
решение по каждому предложению. Если есть существенное противоречие, отклоняй.
Уровень уверенности должен быть обоснован и не выше, чем позволяют данные.

Данные:
{_snapshot(context)}

Аналитик:
{json.dumps(analyst, ensure_ascii=False, indent=1)}

Критик:
{json.dumps(critic, ensure_ascii=False, indent=1)}

Верни строго JSON без markdown:
{{"summary": "вывод", "decisions": [{{"symbol": "BTCUSDT",
"category": "spot", "side": "buy", "decision": "approved|rejected",
"confidence": "high|medium|low", "reasons": ["причина"]}}]}}"""


def _normalize_proposals(raw: dict, max_proposals: int, allowed: set) -> list:
    proposals = raw.get("proposals")

    if not isinstance(proposals, list):
        raise RuntimeError("Аналитик не вернул список proposals")

    result = []

    for item in proposals:
        if not isinstance(item, dict):
            continue

        key = (
            item.get("symbol"),
            item.get("category"),
            item.get("side"),
        )

        if not is_tradable(key[0], key[1], key[2]):
            continue

        if (key[0], key[1]) not in allowed:
            continue

        required = ("entry", "stop", "target", "horizon_minutes", "confidence")

        if any(item.get(field) is None for field in required):
            continue

        if item.get("confidence") not in CONFIDENCE_LEVELS:
            continue

        result.append(item)

    return result[:max_proposals]


def _build_signal(
    proposal: dict,
    decision: dict,
    limits: RiskLimits,
    account: AccountState,
    funding_rate: Decimal = Decimal(0),
) -> dict:
    confidence = decision.get("confidence")

    if confidence not in CONFIDENCE_LEVELS:
        confidence = proposal["confidence"]

    signal = {
        "symbol": proposal["symbol"],
        "category": proposal["category"],
        "side": proposal["side"],
        "entry": str(proposal["entry"]),
        "stop": str(proposal["stop"]),
        "target": str(proposal["target"]),
        "horizon_minutes": int(proposal["horizon_minutes"]),
        "confidence": confidence,
        "funding_rate": str(funding_rate),
        "rationale": str(proposal.get("rationale", "")),
        "risks": [str(risk) for risk in proposal.get("risks", [])],
        "verifier_reasons": [
            str(reason) for reason in decision.get("reasons", [])
        ],
    }

    try:
        idea = TradeIdea(
            symbol=signal["symbol"],
            category=signal["category"],
            side=signal["side"],
            entry=Decimal(signal["entry"]),
            stop=Decimal(signal["stop"]),
            target=Decimal(signal["target"]),
            horizon_minutes=signal["horizon_minutes"],
            funding_rate=funding_rate,
        )
        risk = evaluate(idea, account, limits)
    except Exception as error:
        signal["risk"] = {
            "approved": False,
            "reasons": [f"Ошибка риск-движка: {error}"],
        }
        signal["executable"] = False
        return signal

    signal["risk"] = {
        "approved": risk.approved,
        "reasons": list(risk.reasons),
        "quantity": str(risk.quantity),
        "position_value": str(risk.position_value),
        "max_loss": str(risk.max_loss),
        "net_profit": str(risk.net_profit),
        "reward_risk": str(round(risk.reward_risk, 4)),
    }
    signal["executable"] = risk.approved
    return signal


def run_pipeline(
    results: list[dict],
    external: dict,
    config: dict,
    equity: Decimal = Decimal("1000"),
    client: MozgClient | None = None,
    account: AccountState | None = None,
) -> dict:

    models = config.get("models", {})

    if not all(models.get(role) for role in
               ("analyst", "critic", "verifier")):
        raise ValueError("Не заданы модели всех агентов")

    client = client or MozgClient(int(config.get("timeout_seconds", 180)))
    max_proposals = int(config.get("max_proposals", 3))

    active_results = [
        item for item in results
        if is_active(item.get("symbol"), item.get("category", "spot"))
    ]
    context = {
        "markets": active_results,
        "external": serialize_external(external, include_frozen=False),
        "risk": config.get("risk", {}),
    }
    allowed = {
        (item["symbol"], item.get("category", "spot"))
        for item in active_results
    }
    funding_map = {
        (item["symbol"], item.get("category", "spot")): Decimal(
            str(item.get("funding_rate_last") or 0)
        )
        for item in active_results
    }

    analyst = client.run(
        models["analyst"],
        analyst_prompt(context, max_proposals),
    )
    proposals = _normalize_proposals(analyst, max_proposals, allowed)
    pipeline: dict[str, Any] = {
        "models": dict(models),
        "analyst": analyst,
        "critic": None,
        "verifier": None,
        "signals": [],
    }

    if not proposals:
        return pipeline

    critic = client.run(
        models["critic"],
        critic_prompt(context, {"proposals": proposals}),
    )
    verifier = client.run(
        models["verifier"],
        verifier_prompt(
            context,
            {"proposals": proposals},
            critic,
        ),
    )

    decisions = verifier.get("decisions")

    if not isinstance(decisions, list):
        raise RuntimeError("Проверяющий не вернул список decisions")

    decision_map = {}

    for decision in decisions:
        if isinstance(decision, dict):
            key = (
                decision.get("symbol"),
                decision.get("category"),
                decision.get("side"),
            )
            decision_map[key] = decision

    limits = RiskLimits.from_config(config.get("risk", {}))
    account = account or AccountState(equity)
    signals = []

    for proposal in proposals:
        key = (
            proposal["symbol"],
            proposal["category"],
            proposal["side"],
        )
        decision = decision_map.get(key)

        if not decision:
            continue

        if str(decision.get("decision", "")).lower() != "approved":
            continue

        signal = _build_signal(
            proposal,
            decision,
            limits,
            account,
            funding_map.get(
                (proposal["symbol"], proposal["category"]),
                Decimal(0),
            ),
        )
        signals.append(signal)

        if signal.get("executable"):
            account = AccountState(
                account.equity,
                account.exposure
                + Decimal(signal["risk"]["position_value"]),
                account.open_positions + 1,
                account.daily_pnl,
                account.monthly_pnl,
            )

    pipeline["critic"] = critic
    pipeline["verifier"] = verifier
    pipeline["signals"] = signals
    return pipeline
