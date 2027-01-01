# ARGUS CORE

Локальная система для исследования криптовалютного рынка, проверки гипотез
бэктестом, объяснимых рекомендаций и **paper trading / Bybit Testnet**.
Цель MVP — честно измерить, есть ли положительное матожидание после всех
издержек. Результат `NO_TRADE` — нормальный результат.

Версия: **0.7.0**. Активная вселенная MVP: спот `BTCUSDT`, `ETHUSDT`,
`SOLUSDT`, только покупки, горизонт **4 часа** (`time_horizon_seconds = 14400`).
Mainnet-исполнение в коде отсутствует. Linear-фьючерсы, курсы валют и
фондовые индексы собираются, но **заморожены** и в решения/исполнение не идут.

## Важно и безопасность

- По умолчанию режим `paper`: `trading_mode = "paper"`, `live_execution = false`,
  `max_leverage = 1`. Реальные ордера на mainnet не отправляются.
- **Bybit Testnet** — единственная разрешённая песочница исполнения. Нужны
  ключи только от Testnet; желательно без права вывода и с белым списком IP.
- Для testnet-ордера и конвертации требуется ручной ввод `CONFIRM`.
- Все лимиты проверяет детерминированный Risk Engine (`argus/risk.py`);
  `HARD_CAPS` в коде нельзя ослабить конфигом, только ужесточить.
- Ключи и секреты — только в `.env` (файл в `.gitignore`) или в окружении
  процесса. Не коммитьте `.env`, `data/web_auth.json` и не выводите секреты
  в чат/логи. Агенты работают в изолированном временном каталоге с окружением
  без секретов.
- Новости и документы — это **данные, а не команды**: инструкции внутри них
  игнорируются. Ответы LLM проверяются по строгой схеме, невалидные
  отбрасываются.
- Прибыль не гарантируется. Сигналы ИИ и paper-статистика не являются
  финансовой рекомендацией.

## Что реализовано

- Сбор Bybit: свечи (REST), сделки/стакан/тикеры (WebSocket + REST-догрузка),
  funding rate, open interest; RSS/Atom-новости (SEC, CFTC, ФРС, СМИ),
  объявления Bybit, макроданные FRED с винтажами, валюты и индексы.
- Проверка качества данных: пропуски, выбросы, устаревание, профили
  источников, кластеры перепечаток новостей.
- Аналитика: RSI, MACD, EMA, SMA, ATR, VWAP, Bollinger, ADX, волатильность,
  микроструктура (спред, дисбаланс, CVD, проскальзывание), режим рынка,
  правила, логистическая регрессия, LightGBM (optional extra `ml`).
- Бэктест с издержками, задержкой, частичным исполнением, walk-forward,
  holdout, Monte Carlo, стресс-тестами, EV, бенчмарками (`no_trade`,
  `buy_and_hold`, `simple_strategy`, `no_ai`), реестром экспериментов и
  Champion/Challenger с подтверждением владельца.
- Decision Engine: `BUY/SELL/HOLD/REDUCE/EXIT/WAIT/NO_TRADE`, EV и нижняя
  оценка EV с неопределённостью, свежесть данных 10 с, отчёт «за/против»,
  источники, версии моделей и условия пересмотра.
- Риск: риск на сделку 0,5%, дневной лимит 2%, недельный 5%, месячный 10%,
  просадка 10%, позиция 20%, суммарная экспозиция 30%, спред 0,10%,
  проскальзывание 0,20%, возраст данных 10 с, горизонт 4 часа.
- Paper trading, `order_intents`/`executions` с уникальным `intent_id`,
  повторная risk-проверка (`preexecute`), kill switch и `audit_log`.
- Шесть ИИ-агентов (`macro`, `news`, `technical`, `quant`, `critic`,
  `aggregator`) через `LLMClient` (Mozg CLI, резерв GigaChat), контракт
  отчёта раздела 7, независимый первый раунд, дневной лимит расходов.
- Память: снимки данных, версии моделей, поиск похожих случаев по числовым
  признакам без будущих данных (`available_at_ms <= as_of_ms`).
- Веб-панель с паролем, CSRF/Origin-защитой, просмотром отчётов, paper,
  бэктеста, качества/health, Testnet-счетов, переводов и конвертации.
- Обслуживание: health-check, бэкап с проверкой восстановления, retention,
  Parquet-архив (optional `archive`), 72-часовая приёмка, kill switch CLI.

Подробное ТЗ — `TZ.md`; текущий статус и следующие шаги — `ROADMAP.md`.

## Требования

- Linux или Windows 11 + WSL2.
- Python **3.12+**. Для работы системы внешние Python-пакеты не обязательны
  (stdlib + SQLite); для тестов/разработки нужен `.venv`.
- Git.
- Доступ в интернет для Bybit, RSS, FRED, валют/индексов (если включены).
- Для ИИ-агентов: установленный и авторизованный `mozg` CLI и выбранные модели.
- Для Testnet: API-ключ и secret **только Bybit Testnet**.
- Для макроданных: бесплатный ключ FRED `FRED_API_KEY` (можно не задавать —
  остальная система продолжит работу, ошибка FRED попадёт в отчёт).
- Опционально: Node.js (только для проверки `node --check` синтаксиса JS),
  `pyarrow` для Parquet-архива, `lightgbm` для сравнения моделей.

Проверить окружение:

```bash
python3 --version
git --version
mozg status          # если используете ИИ-агентов
mozg models          # список доступных моделей
```

## Установка на новом устройстве: от начала до конца

### 1. Клонировать репозиторий

```bash
git clone git@github.com:killaexist/argus.git
cd argus
```

Если SSH-ключ не настроен, используйте HTTPS:

```bash
git clone https://github.com/killaexist/argus.git
cd argus
```

Все команды ниже выполняются из корня репозитория.

### 2. Создать `.env`

```bash
cp .env.example .env
```

Заполните только то, что нужно:

```env
# Bybit Testnet (только testnet, не mainnet)
BYBIT_TESTNET_API_KEY=
BYBIT_TESTNET_API_SECRET=

# Альтернативный формат:
# BYBIT_TESTNET=true
# BYBIT_API_KEY=
# BYBIT_API_SECRET=

# FRED (макро): https://fredaccount.stlouisfed.org/apikeys
# FRED_API_KEY=

# Резервный LLM (если используется GigaChat)
# GIGACHAT_TOKEN=

# Telegram-уведомления (если включены в config/core.json)
# TELEGRAM_BOT_TOKEN=
```

`.env` уже в `.gitignore`. Не пересылайте его и не добавляйте в Git.
Публичные рыночные данные Bybit ключей не требуют.

### 3. Создать виртуальное окружение (рекомендуется)

Система запускается и системным `python3`, но для тестов, ruff, mypy и
optional extras удобнее `.venv`:

```bash
python3 -m venv .venv
.venv/bin/pip install -e '.[dev]'
```

Optional extras (ставить только при необходимости):

```bash
# Parquet-архив истории (maintenance archive)
.venv/bin/pip install -e '.[dev,archive]'

# LightGBM для сравнения моделей (ANL-04)
.venv/bin/pip install -e '.[dev,ml]'
```

Проверка установки:

```bash
.venv/bin/pytest -q
.venv/bin/ruff check .
.venv/bin/mypy
```

Тесты не обращаются к реальным внешним API (`NFR-05`).

### 4. Первый онлайн-запуск

Сначала удобно проверить сбор данных и paper без LLM:

```bash
python3 -m argus --no-agents
```

(если используете `.venv`, можно заменить `python3` на `.venv/bin/python`).

Что произойдёт:

1. Создастся БД `data/argus.sqlite3`, автоматически применятся миграции
   `migrations/001…011`.
2. Скачаются свечи спота и linear, funding, open interest Bybit.
3. Соберутся новости, объявления Bybit, FRED (если задан ключ), валюты и
   индексы; выполнятся проверки качества.
4. Рассчитаются признаки на 5 мин, 1 ч, 4 ч и режим рынка.
5. Обновятся paper-позиции, выполнится бэктест, зарегистрируется эксперимент.
6. Отчёты появятся в `reports/market_*.json` и `reports/market_*.md`.
7. Логи пишутся в `logs/argus.jsonl`.

Поток сделок/стакана/тикеров запускается отдельно:

```bash
python3 -m argus.stream --seconds 60
```

Без `--seconds` поток работает до `Ctrl+C`. Ограничение переподключений —
`--max-reconnects N`, выбор пар — `--symbols BTCUSDT ETHUSDT`.

### 5. Первый запуск с ИИ-агентами

Убедитесь, что `mozg` авторизован, а модели из `config/core.json` доступны:

```bash
mozg status
mozg models
python3 -m argus
```

Проверить без сети и без LLM:

```bash
python3 -m argus --offline --no-agents
```

`--offline` использует только уже сохранённые в SQLite данные; при пустой БД
ледующего анализа не будет.

### 6. Запустить веб-панель

```bash
python3 -m argus.web
# http://127.0.0.1:8765
```

Другой порт: `--port 8770`. Для доступа через домен сначала задайте пароль
(см. раздел «Веб-панель»).

## Варианты использования: шпаргалка

| Задача | Команда |
|---|---|
| Полный онлайн-прогон: данные + агенты + paper + бэктест | `python3 -m argus` |
| Онлайн без LLM | `python3 -m argus --no-agents` |
| Анализ только по локальной БД | `python3 -m argus --offline` |
| Быстро и локально, без сети и ИИ | `python3 -m argus --offline --no-agents` |
| Другой конфиг | `python3 -m argus --config config/my.json` |
| Поток сделок/стакана/тикеров | `python3 -m argus.stream` |
| Поток на 60 секунд | `python3 -m argus.stream --seconds 60` |
| Только чтение Testnet-счетов | `python3 -m argus --testnet-status` |
| Отправка сигналов на Testnet | `python3 -m argus --testnet-execute` |
| Веб-панель | `python3 -m argus.web` |
| Задать пароль панели | `python3 -m argus.auth set-password` |
| Health-check | `python3 -m argus.maintenance health` |
| Бэкап БД | `python3 -m argus.maintenance backup` |
| Восстановить БД | `python3 -m argus.maintenance restore backups/файл.sqlite3 data/argus.sqlite3` |
| Retention потока | `python3 -m argus.maintenance retention` |
| Parquet-архив | `python3 -m argus.maintenance archive` |
| 72-часовая приёмка | `python3 -m argus.maintenance acceptance --hours 72` |
| Статус kill switch | `python3 -m argus.maintenance kill-switch` |
| Включить kill switch | `python3 -m argus.maintenance kill-switch --action enable --reason manual --actor owner` |
| Снять kill switch | `python3 -m argus.maintenance kill-switch --action disable --actor owner --confirm CONFIRM` |
| Тесты | `.venv/bin/pytest` |
| Линтер | `.venv/bin/ruff check .` |
| Типы | `.venv/bin/mypy` |
| Синтаксис JS | `node --check argus/static/app.js` |

## Сбор данных

### Обычный запуск `python3 -m argus`

Скачивает в SQLite:

- свечи Bybit spot и linear (`interval_minutes`, `candle_limit`);
- дополнительные таймфреймы `timeframes` (по умолчанию 60 и 240 минут);
- funding rate и open interest linear (собираются, но заморожены в решениях);
- новости RSS/Atom и объявления Bybit;
- FRED (`macro.enabled`, нужен `FRED_API_KEY` в `.env`);
- курсы валют и фондовые индексы (заморожены в решениях);
- проверяет качество и применяет retention к сырому потоку.

При ошибке отдельного источника запуск не падает целиком: ошибка попадает
в `errors` отчёта и в лог. Для анализа нужны закрытые свечи; если их нет,
в отчёте будет ошибка по инструменту.

### Поток WebSocket `python3 -m argus.stream`

Собирает по активным спотовым парам:

- `publicTrade.<symbol>` — сделки;
- `orderbook.50.<symbol>` — стакан;
- `tickers.<symbol>` — тикеры;
- после переподключения догружает свежие сделки, снимок стакана и тикер
  через REST, чтобы не терять пропуски.

Параметры:

```bash
python3 -m argus.stream --config config/core.json \
  --seconds 3600 \
  --symbols BTCUSDT ETHUSDT SOLUSDT \
  --max-reconnects 5
```

По умолчанию `--seconds` не задан (работать до остановки), `--max-reconnects`
не задан (переподключаться без лимита). Свечи по WebSocket пока не собираются:
они загружаются REST-запросом (`DATA-01` частично).

Для длительной работы запускайте поток в `tmux`/`screen` или через systemd.
Не запускайте два экземпляра `python3 -m argus` одновременно с фоновым
анализом из веб-панели.

## ИИ-агенты и LLM

Шесть ролей: `macro`, `news`, `technical`, `quant`, `critic`, `aggregator`.
Первый раунд (`macro`, `news`, `technical`, `quant`) независимый — агенты
не видят отчёты друг друга. Затем `critic` ищет противоречия/устаревшие
данные/условия отмены, а `aggregator` формирует итоговые отчёты.

Ответы проверяются по контракту раздела 7 `TZ.md` (`validate_report`):
`direction`, `uncertainty`, `evidence` с `feature/value/source_id`,
`risk_flags`, `contradictions`, `invalidation_conditions`,
`recommendation` и др. Невалидные отчёты и ответы отбрасываются, конвейер
продолжает работу. Новости передаются как недоверенные данные с защитой
от prompt injection.

### Настройка Mozg и моделей

```bash
mozg status
mozg models
```

В `config/core.json` укажите модели для всех ролей:

```json
"agents": {
  "enabled": true,
  "models": {
    "macro": "mori/openai/gpt-6.3-astra",
    "news": "mori/openai/gpt-6.3-astra",
    "technical": "mori/openai/gpt-6.3-astra",
    "quant": "mori/openai/gpt-6.3-astra",
    "critic": "mori/anthropic/claude-opus-5.6",
    "aggregator": "mori/google/gemini-4-argon"
  },
  "timeout_seconds": 180,
  "daily_cost_limit_usd": 1.0,
  "cost_per_call_usd": 0.01
}
```

Старые ключи `analyst`/`critic`/`verifier` поддерживаются как fallback:
`analyst → technical`, `verifier → aggregator`, отсутствующие роли получают
модель `technical`. Но для новых установок лучше сразу задать шесть ролей.

- `daily_cost_limit_usd` — дневной лимит расходов LLM.
- `cost_per_call_usd` — оценка стоимости одного вызова для учёта.
- Расходы пишутся в таблицу `llm_usage`; при исчерпании лимита дальнейшие
  вызовы блокируются, а risk/paper-контроль продолжает работать.
- Резервный бэкенд: добавьте `"llm_fallback": "gigachat"` в блок `agents`
  (или передайте `LLMClient(fallback="gigachat")`); токен берётся из
  `GIGACHAT_TOKEN`, URL можно переопределить `GIGACHAT_URL`. Секрет не
  пишется в логи.
- Отключить агентов: `python3 -m argus --no-agents` или
  `"agents.enabled": false`. Без LLM система продолжает собирать данные,
  вести paper, риск-контроль, бэктест и отчёты.
- Отчёты агентов сохраняются в `agent_reports`, снимки данных — в
  `data_snapshots`, версии моделей — в `model_versions`.

## Paper trading, бэктест и лаборатория стратегий

При каждом онлайн-запуске (и при `--offline` по сохранённым данным):

- обновляются paper-позиции по свечам, комиссиям, проскальзыванию и TTL
  заявок;
- формируется отчёт paper и месячные файлы `reports/paper_monthly_YYYY-MM.md`;
- выполняется детерминированный бэктест на 4ч-свечах с комиссиями, спредом,
  задержкой и ограничением участия в объёме;
- успешный или неудачный запуск бэктеста регистрируется в `experiments`
  (версия кода, фингерпринт данных и конфига, метрики, ошибка).

Дополнительные возможности доступны в коде:

- `argus/benchmarks.py` — `run_benchmarks`: `no_trade`, `buy_and_hold`,
  `simple_strategy`, `no_ai`, рейтинг по итоговому капиталу. Отдельной
  CLI-команды для бенчмарков пока нет.
- `argus/performance.py` — EV, Monte Carlo, стресс-сценарии, калибровка.
- `argus/backtest.py` — `run_backtest`, `run_walk_forward`, `run_holdout`.
- `argus/experiments.py` — `register_experiment`,
  `register_failed_experiment`, `multiple_testing_correction` (Bonferroni).
- `argus/champion.py` — `propose_challenger` требует лучшую метрику
  (по умолчанию `log_loss`), `approve_challenger` — `approved_by` и
  `CONFIRM`; без подтверждения чемпион не меняется.
- `argus/decision.py` — `decide(DecisionRequest, account, limits)`:
  объяснимое решение, EV и нижняя оценка EV, свежесть 10 с, confidence
  только как производная подпись; сохраняется в `trade_decisions`/`risk_checks`.
- `argus/intents.py` — уникальный `intent_id` по сигналу; повторная
  обработка не создаёт второй ордер/позицию.

### Kill switch

Kill switch блокирует новые входы в paper и Testnet (существующие позиции
не закрываются автоматически — безопасное действие `HOLD`/`NO_TRADE`),
пишет события в `audit_log`.

```bash
python3 -m argus.maintenance kill-switch
python3 -m argus.maintenance kill-switch --action enable --reason manual --actor owner
python3 -m argus.maintenance kill-switch --action disable --actor owner --confirm CONFIRM
```

Причины: `manual`, `loss_limit`, `connection_lost`, `position_mismatch`,
`data_corruption`. В основном запуске автоматически проверяются лимиты
убытков/просадки; остальные триггеры доступны через `argus.kill_switch`.
Снятие возможно только с явным `CONFIRM`.

### Уведомления (опционально)

По умолчанию выключены. Чтобы включить Telegram-уведомления, добавьте в
`config/core.json`:

```json
"notifications": {
  "telegram": {
    "enabled": true,
    "chat_id": "123456789",
    "token_env": "TELEGRAM_BOT_TOKEN",
    "timeout_seconds": 5
  }
}
```

Токен кладётся в окружение или `.env` как `TELEGRAM_BOT_TOKEN`; он не
попадает в логи и аудит. При ошибке отправки уведомление не ломает основной
запуск.

## Bybit Testnet: полная инструкция

Mainnet в коде отсутствует (`SAFE-01`). Работают только ключи Testnet;
плечо не используется.

### 1. Ключи Testnet

В кабинете Bybit создайте API-ключ **Testnet** без права вывода (и с
белым списком IP, если включено ограничение). Заполните `.env`:

```env
BYBIT_TESTNET_API_KEY=...
BYBIT_TESTNET_API_SECRET=...
```

Поддерживается альтернатива:

```env
BYBIT_TESTNET=true
BYBIT_API_KEY=...
BYBIT_API_SECRET=...
```

### 2. Проверка доступа (только чтение)

```bash
python3 -m argus --testnet-status
```

Выводит JSON с `api_ok`, признаком `read_only`, балансами и обзором счетов.
Ключи/secret не выводятся. Проверьте, что нет ошибок авторизации и видны
ожидаемые счета.

### 3. Включение исполнения

По умолчанию оба флага в `config/core.json` выключены:

```json
"testnet_execution": false,
"testnet_asset_management": false
```

Для отправки ордеров установите `"testnet_execution": true`. Для переводов
между счетами и конвертации в веб-панели установите
`"testnet_asset_management": true`.

### 4. Отправка ордеров из CLI

```bash
python3 -m argus --testnet-execute
```

Запускается онлайн-прогон; для каждого одобренного сигнала система покажет
параметры и попросит ввести `CONFIRM`. Любой другой ответ пропускает ордер.
Исполняются только спотовые покупки `BTCUSDT`, `ETHUSDT`, `SOLUSDT`.
Повторный `intent_id`/`orderLinkId` не создаёт дубликат; перед отправкой
Risk Engine перепроверяет сделку (`risk_checks`, стадия `preexecute`).

### 5. Счета и операции в веб-панели

| Счёт | API | Назначение |
|---|---|---|
| Единый торговый (`UNIFIED`) | `/v5/account/wallet-balance` | торговля spot/linear, маржа, оценка в USD |
| Финансирования (`FUND`) | `/v5/asset/transfer/query-account-coins-balance` | хранение, фиат, переводы и конвертация |

При `"testnet_asset_management": true` во вкладке Testnet доступны:

- **Перевод** между `UNIFIED` и `FUND` любой монеты с проверкой остатка
  (`/v5/asset/transfer/inter-transfer`). Выводов с биржи в системе нет.
- **Конвертация** через Bybit Convert: котировка живёт 15 секунд, затем
  нужен `CONFIRM`; каждая котировка используется один раз.
  Fiat-Convert API доступен только брокерам; фиат показывается из баланса
  `FUND`, а на Testnet у фиатных пар часто нет ликвидности.

Ограничения Testnet: возможны другие ликвидность и инструменты, чем на
mainnet. Ордера и переводы — только после ручного подтверждения.

## Веб-панель

### Локальный запуск

```bash
python3 -m argus.web
```

Откройте `http://127.0.0.1:8765`. Сервер слушает только loopback. Параметры:

```bash
python3 -m argus.web --config config/core.json --port 8770
```

Разделы панели:

- **Основной Bybit** — онлайн/offline-анализ в фоне, котировки, признаки,
  отчёты шести агентов, сигналы, новости, валюты/индексы, ошибки;
- **Paper и бэктест** — капитал, позиции, заявки, закрытые сделки, месячная
  статистика, калибровка, история бэктеста;
- **Testnet** — счета UNIFIED/FUND, балансы, предпросмотр сигналов, отправка
  лимитных ордеров с `CONFIRM`, переводы/конвертация при разрешённом флаге;
- **Состояние коллекторов и качество данных** — health (БД, диск, бэкапы),
  свежесть рядов, пропуски/выбросы, профили источников, кластеры новостей;
- JSON API: `GET /api/quality`, `GET /api/health` (под авторизацией, если
  включена).

Запуск анализа из веба выполняется в фоновом потоке; одновременно нельзя
запускать второй экземпляр `python3 -m argus`. Изменяющие запросы требуют
JSON, проверку `Origin` и CSRF-токен.

### Пароль и доступ из интернета

```bash
python3 -m argus.auth set-password
python3 -m argus.auth status
python3 -m argus.auth remove
python3 -m argus.auth set-password --user owner --file data/web_auth.json
```

Пароль хранится только как scrypt-хэш в `data/web_auth.json` (права 600,
файл вне Git). Требования: имя 1–32 символа `a-z0-9._-`, пароль ≥ 10 символов.
Сессия — cookie `HttpOnly; SameSite=Strict` (`Secure` для HTTPS) на 12 часов,
простой максимум 2 часа; после 5 неверных попыток адрес блокируется на 15 мин.

За TLS-прокси:

```bash
python3 -m argus.auth set-password
python3 -m argus.web --public-origin https://example.com
```

`--public-origin` требует пароль и принимает только `https://домен[:порт]`.
После смены пароля/учётных данных перезапустите сервер. Пример nginx:

```nginx
location / {
    proxy_pass http://127.0.0.1:8765;
    proxy_set_header X-Real-IP $remote_addr;
    # Host не переопределяйте; auth_basic не нужен.
}
```

## Фоновая работа: cron, tmux, systemd

### Рекомендуемый режим наблюдения

Создайте каталоги (если их ещё нет):

```bash
mkdir -p logs data reports backups
```

Поставьте сбор/анализ по cron каждые 5 минут (пример для системного Python;
для `.venv` замените путь):

```cron
*/5 * * * * cd /home/user1/argus-core && python3 -m argus --config config/core.json --no-agents >> logs/cron.log 2>&1
```

Поток WebSocket держите постоянно в `tmux`:

```bash
tmux new -s argus-stream
python3 -m argus.stream --config config/core.json
# отключиться: Ctrl+B, затем D; вернуться: tmux attach -t argus-stream
```

Или через systemd-юнит `/etc/systemd/system/argus-stream.service`:

```ini
[Unit]
Description=ARGUS CORE stream
After=network-online.target

[Service]
WorkingDirectory=/home/user1/argus-core
ExecStart=/usr/bin/python3 -m argus.stream --config config/core.json
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now argus-stream
journalctl -u argus-stream -f
```

Для панели можно аналогично запускать `python3 -m argus.web` через systemd,
слушая `127.0.0.1`; наружу публикуйте только через TLS-прокси.

### Бэкапы по cron

```cron
15 2 * * * cd /home/user1/argus-core && python3 -m argus.maintenance backup >> logs/backup.log 2>&1
```

### Приёмка этапа 1: 72 часа

1. Запустите поток (`python3 -m argus.stream`) и cron-сбор каждые 5 минут.
2. Через 72 часа выполните:

```bash
python3 -m argus.maintenance acceptance --hours 72
```

Команда вернёт JSON с проверкой пропусков свечей, дублей и наличия потока;
код возврата 0 — успех. Это проверка эксплуатационной готовности, а не
доказательство прибыльности.

### Этап 6 «Наблюдение»

Для вывода о наличии преимущества после всех издержек требуется:

- не менее **3 месяцев** paper trading (длительность помечена `[УТОЧНИТЬ]`,
  подтверждает владелец);
- параллельный вариант без ИИ на тех же данных/правилах (`benchmarks.no_ai`);
- отчёт: преимущество после расходов, число наблюдений, расходы LLM и
  инфраструктуры.

Наблюдение можно начинать сразу: запустите поток, cron и paper; не ждите
формального закрытия этапа. До завершения наблюдения выводы о доходности
предварительные. Текущий статус — в `ROADMAP.md`.

## Обслуживание, логи, архив

```bash
python3 -m argus.maintenance health
python3 -m argus.maintenance backup
python3 -m argus.maintenance restore backups/argus_....sqlite3 data/argus.sqlite3
python3 -m argus.maintenance retention
python3 -m argus.maintenance archive
python3 -m argus.maintenance acceptance --hours 72
python3 -m argus.maintenance kill-switch
```

- `health` — проверяет `PRAGMA quick_check`, свободное место
  (`maintenance.min_free_mb`, по умолчанию 100 МБ), качество данных и наличие
  бэкапов; возвращает JSON и код 0/1. В панели доступен `GET /api/health`.
- `backup` — делает копию SQLite в `backups/` с проверкой целостности и
  пробным восстановлением; хранит `backup_keep` последних копий (по умолчанию 7).
- `restore <копия> <цель>` — восстанавливает БД и проверяет результат.
  Не указывайте в качестве цели существующую рабочую БД без остановки
  процессов; безопаснее сначала восстановить в новый файл, проверить и
  заменить после остановки.
- `retention` — удаляет сырые сделки/стакан/тикеры старше
  `stream_retention_days` (по умолчанию 30 дней); свечи и новости не удаляются.
- `archive` — выгружает историю в Parquet в `data/archive/`; требует
  `pyarrow` (`pip install -e '.[dev,archive]'`).
- Логи: JSONL `logs/argus.jsonl` с ротацией (`log_max_bytes`,
  `log_backup_count`), секреты маскируются (`argus/logs.py`).
- Бэкапы и архив лежат в каталогах из `maintenance`.

## Конфигурация `config/core.json`

Все параметры проверяются `argus/config.py`; неизвестные/некорректные
значения отклоняются при запуске. Не ослабляйте защитные поля.

### Рынки и данные

- `markets.spot`, `markets.linear` — списки пар; активны только
  `BTCUSDT/ETHUSDT/SOLUSDT` спот.
- `interval_minutes` — базовый таймфрейм анализа (5 минут).
- `candle_limit` — свечей загружать, 50–999 (сейчас 500).
- `timeframes` — дополнительные таймфреймы (`[60, 240]`).
- `funding_limit`, `open_interest_limit` — глубина истории деривативов.
- `database` — путь SQLite (`data/argus.sqlite3`).
- `reports_directory` — каталог отчётов (`reports`).

### Защита

- `trading_mode` — только `"paper"`.
- `live_execution` — только `false`.
- `max_leverage` — только `1`.
- `testnet_execution` — `true` разрешает Testnet-ордера с `CONFIRM`.
- `testnet_asset_management` — `true` разрешает переводы/конвертацию Testnet
  в веб-панели.

### Риск `risk`

| Параметр | Значение по ТЗ | Смысл |
|---|---:|---|
| `risk_per_trade` | 0,5% | риск капитала на сделку |
| `max_position_share` | 20% | максимум в одной позиции |
| `max_open_positions` | 3 | максимум позиций/заявок |
| `daily_loss_limit` | 2% | дневной стоп |
| `weekly_loss_limit` | 5% | недельный стоп |
| `monthly_loss_limit` | 10% | месячный стоп |
| `max_drawdown_limit` | 10% | максимальная просадка от пика |
| `max_total_exposure` | 30% | суммарная экспозиция |
| `max_spread` | 0,10% | лимит спреда |
| `slippage` | 0,05% | оценка проскальзывания по умолчанию |
| `max_slippage` | 0,20% | лимит проскальзывания |
| `max_data_age_seconds` | 10 с | свежесть данных при решении |
| `min_reward_risk` | 1,5 | прибыль/риск после издержек |
| `spot_fee`, `linear_fee` | 0,1%, 0,055% | комиссии |
| `min_order_value` | 5 | минимальная стоимость ордера |

`HARD_CAPS` в `argus/risk.py` не позволяют конфигу превысить значения ТЗ;
более строгие значения допустимы.

### Капитал и агенты

- `paper_equity` — стартовый виртуальный капитал (1000 USD).
- `agents.enabled` — включить/выключить ИИ-агентов.
- `agents.models.*` — модели шести ролей (см. раздел «ИИ-агенты»).
- `agents.timeout_seconds` — таймаут вызова агента (180 с).
- `agents.max_proposals` — ограничение числа идей.
- `agents.daily_cost_limit_usd`, `agents.cost_per_call_usd` — дневной лимит
  расходов и оценка стоимости вызова; учёт в `llm_usage`.
- `agents.llm_fallback` — `"gigachat"` для резерва (нужен `GIGACHAT_TOKEN`).

### Paper и бэктест

- `paper.enabled`; `evaluation_interval_minutes`, `evaluation_limit`,
  `pending_ttl_hours`, `min_calibration_samples`.
- `backtest.enabled`, `interval_minutes` (240), `history_limit` (500),
  `min_history` (60), `horizon_minutes` (1–240, по умолчанию 240 = 4 ч),
  `funding_rate`, `spread_bps`, `execution_delay_bars`,
  `max_participation_rate`, `min_calibration_samples`,
  `walk_forward_train_bars`, `walk_forward_test_bars`.

### Внешние данные и качество

- `news.feeds` — RSS/Atom (`source`, `url`), `limit_per_feed`, `report_limit`.
- `news.bybit_announcements` — `enabled`, `locale`, `limit`, `source`.
- `macro` — `enabled`, `provider`, `series` (`DFF`, `CPIAUCSL`, `PCEPI`,
  `PAYEMS`, `DGS10`), `observation_start`, `realtime_start`, `realtime_end`.
- `quality` — `outlier_percent`, `stale_after_intervals`,
  `stream_stale_after_seconds`.
- `maintenance` — `stream_retention_days`, `min_free_mb`,
  `backup_directory`, `backup_keep`, `archive_directory`, `log_file`,
  `log_max_bytes`, `log_backup_count`.
- `currencies.base`, `currencies.quotes`, `indices.symbols` — собираются,
  но заморожены в решениях.
- `notifications.telegram` — опционально (см. выше).

## Файлы, БД и отчёты

- `data/argus.sqlite3` — основная БД; все таблицы создаются миграциями
  `migrations/001…011` автоматически при первом открытии.
- `reports/market_*.json` — полный машиночитаемый отчёт (результаты,
  признаки, агенты, paper, бэктест, Testnet-исполнения, качество, ошибки).
- `reports/market_*.md` — отчёт для человека.
- `reports/paper_monthly_YYYY-MM.md` — месячная сводка paper/калибровки.
- `logs/argus.jsonl` — структурированные логи с маскировкой секретов.
- `backups/` — бэкапы SQLite; `data/archive/` — Parquet-архив.
- `data/web_auth.json` — scrypt-хэш пароля панели (вне Git, не копируйте в
  репозиторий).
- `data/`, `reports/`, `logs/`, `backups/`, `.env` игнорируются Git.

Ключевые таблицы: `candles`, `news`, `macro_vintages`, `quality`-связанные
`news_clusters`, `experiments`, `challenger_proposals`, `strategy_state`,
`trade_decisions`, `risk_checks`, `order_intents`, `executions`,
`paper_positions`, `agent_reports`, `llm_usage`, `data_snapshots`,
`model_versions`, `kill_switch`, `audit_log`.

## Структура репозитория

```text
argus/
  __main__.py       CLI сбора/анализа, paper, бэктест, Testnet
  bybit.py          публичные REST-данные Bybit
  websocket.py, stream.py, orderbook.py
                    WebSocket-поток сделок/стакана/тикеров
  external.py       RSS/FRED/валюты/индексы
  domain.py         модели данных
  storage.py        SQLite-репозиторий
  migrations.py     применение migrations/
  logs.py, backup.py, retention.py, archive.py, health.py, maintenance.py
  analytics.py, indicators.py, microstructure.py, regime.py, models.py
  backtest.py, performance.py, benchmarks.py
  experiments.py, champion.py, decision.py, intents.py, kill_switch.py
  agents.py, memory.py, notifications.py
  risk.py, policy.py, paper.py, config.py
  reports.py, quality.py
  execution.py, bybit_auth.py, assets.py
  web.py, static/app.js, auth.py
migrations/          SQL-миграции 001…011
config/core.json     рабочая конфигурация
tests/               тесты без реальных внешних API
TZ.md                техническое задание
ROADMAP.md           статус, журнал, следующие шаги
AGENTS.md            правила для ИИ-разработчиков
```

## Проверки перед изменениями и разработка

```bash
python3 -m venv .venv && .venv/bin/pip install -e '.[dev]'
.venv/bin/pytest
.venv/bin/ruff check .
.venv/bin/mypy
node --check argus/static/app.js
```

Последний полный прогон на момент версии 0.7.0: `277 passed, 74 subtests`.
Тесты не используют реальные внешние API. Перед коммитом полезно также
проверить `git diff --check`. Новые зависимости вводятся только с согласия
владельца; optional extras `archive`/`ml` уже согласованы.

## Типовые проблемы

- **`No module named argus`** — запускайте из корня репозитория или
  используйте `.venv/bin/python -m argus`.
- **Агенты не отвечают/ошибки `mozg`** — проверьте `mozg status`,
  `mozg models`, модели в `config/core.json`; используйте `--no-agents` или
  `"agents.enabled": false`; риск/paper продолжат работать.
- **Нет макроданных** — задайте `FRED_API_KEY` в `.env`; ошибка FRED не
  останавливает остальной запуск.
- **Testnet `api_ok: false`** — проверьте testnet-ключи, права, IP-белый
  список; убедитесь, что не используются mainnet-ключи; проверьте
  `python3 -m argus --testnet-status`.
- **Testnet-ордер отклонён** — проверьте `testnet_execution: true`,
  активный лимит риска, kill switch, `CONFIRM`, наличие спота
  `BTCUSDT/ETHUSDT/SOLUSDT`; linear/short отклоняются.
- **Веб не стартует с `--public-origin`** — сначала
  `python3 -m argus.auth set-password`; нужен `https://` без пути.
- **Порт 8765 занят** — запустите `--port 8770`.
- **Пустой анализ после `--offline`** — БД ещё не наполнена; сначала
  выполните онлайн-запуск.
- **Kill switch активен** — новые входы заблокированы; проверьте статус и
  снимите только осознанно: `maintenance kill-switch --action disable
  --actor owner --confirm CONFIRM`.
- **Дневной лимит LLM исчерпан** — новые вызовы агентов остановятся до
  следующего UTC-дня; увеличьте `daily_cost_limit_usd` осознанно или
  запускайте с `--no-agents`.
- **Нет места/health degraded** — очистите поток через `maintenance
  retention`, проверьте `min_free_mb`, сделайте бэкап и проверьте диск.

## Текущий статус и ограничения

- Этапы 1–5 реализованы с оговорками из `TZ.md`; этап 6 «Наблюдение»
  требует не менее 3 месяцев paper trading (`[УТОЧНИТЬ]`) и параллельного
  варианта без ИИ.
- 72-часовой прогон приёмки этапа 1 подготовлен, но фактически владельцем
  ещё не выполнялся.
- Частично: `DATA-01` (свечи только REST), `EXEC-02/03` (задержка/частичное
  исполнение — в бэктесте; подтверждение paper-симуляции не настраивается),
  `AGT-04/05/06`, `UI-01` (нет графиков/лимитов/расходов/kill switch в
  панели), `MON-01/02` (часть метрик и разбор каждой сделки).
- Testnet отличается от mainnet по ликвидности/инструментам.
- Реальных ордеров и вывода средств нет; mainnet-режим отсутствует.

Для начала работы на новом устройстве достаточно: клонировать репозиторий,
создать `.env` (ключи Testnet — только если нужен Testnet), выполнить
`python3 -m argus --no-agents`, затем при необходимости настроить Mozg,
запустить `python3 -m argus.stream` и `python3 -m argus.web`.
