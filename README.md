# ARGUS CORE

Локальная платформа исследования криптовалютных рынков и paper trading
на данных Bybit. Нужна для автоматического сбора рыночных данных, анализа
внутренними ИИ-агентами и проверки торговых гипотез без реального риска.

## Важно

- Прибыль не гарантируется. Уровни уверенности `high/medium/low` требуют
  статистической проверки на бэктесте и paper trading.
- По умолчанию работает только режим `paper`, реальные ордера не отправляются.
- Плечо в конфиге ограничено строго `1x`, шорт на споте запрещён.
- Горизонт сделки в риск-движке — от 1 до 14 дней.
- Bybit Testnet поддерживается отдельно; mainnet в коде отключён.
- Для testnet-ордера нужно вручную ввести `CONFIRM` по каждому сигналу.

## Требования

- Python 3.12+ (внешние Python-пакеты не нужны).
- Доступ к интернету для Bybit, RSS-лент, курсов валют и индексов.
- Windows 11 + WSL2 или Linux.
- Для ИИ-агентов: установленный и авторизованный `mozg` CLI.
- Для торговли на testnet: API-ключ и secret **только Bybit Testnet**.

Проверить окружение:

```bash
python3 --version
mozg status
mozg models
```

## Быстрый старт

Из корня проекта:

```bash
python3 -m unittest discover -s tests
python3 -m argus
```

Первый онлайн-запуск:

1. Скачает свечи spot и linear, funding rate и открытый интерес Bybit.
   Поток сделок, стакана и тикеров спота собирается отдельно:
   `python3 -m argus.stream --seconds 60` (или без `--seconds` до Ctrl+C).
2. Соберёт RSS-новости и объявления Bybit, макроданные FRED, курсы валют и фондовые индексы; проверит качество данных.
3. Рассчитает признаки на 5 мин, 1 ч и 4 ч.
4. Запустит агентов Аналитик → Критик → Проверяющий через Mozg CLI.
5. Обновит paper-позиции и бэктест.
6. Сохранит отчёты в `reports/`.

База данных создаётся автоматически: `data/argus.sqlite3`. Схема обновляется
версионированными миграциями из `migrations/` при каждом запуске.

## Команды

| Команда | Что делает |
|---|---|
| `python3 -m argus` | Полный онлайн-запуск: данные, агенты, paper, бэктест |
| `python3 -m argus --offline` | Анализ по уже сохранённым данным без сети |
| `python3 -m argus --no-agents` | Запуск без вызовов Mozg CLI |
| `python3 -m argus --offline --no-agents` | Быстрый локальный прогон без сети и ИИ |
| `python3 -m argus --config path.json` | Использовать другой файл конфигурации |
| `python3 -m argus --testnet-status` | Проверить ключи и баланс Bybit Testnet, только чтение |
| `python3 -m argus --testnet-execute` | Отправить сигналы на testnet после ручного `CONFIRM` |
| `python3 -m unittest discover -s tests` | Запустить тесты |

По умолчанию `testnet_execution` выключен, поэтому `--testnet-execute`
не отправит ордер, пока вы явно не включите режим в конфиге.

## Веб-интерфейс

```bash
python3 -m argus.web
```

Откройте `http://127.0.0.1:8765` (другой порт: `--port`). Сервер слушает
только локальный интерфейс, внешние Python-пакеты и сборка JS не нужны.

Разделы:

- **Основной Bybit** — онлайн/offline-запуск анализа, котировки, признаки,
  все предложения и проверки агентов, новости, валюты, индексы и ошибки.
  Mainnet-исполнения в веб-интерфейсе нет.
- **Paper и бэктест** — капитал, позиции, заявки, закрытые сделки,
  месячная статистика, калибровка и история бэктеста.
- **Testnet** — оба счёта Bybit со всеми монетами (крипто и фиат),
  управление средствами, предпросмотр исполняемых сигналов и отправка
  каждого лимитного ордера после ввода `CONFIRM`. Для ордеров нужно включить
  `testnet_execution` в `config/core.json`; linear и другие инструменты
  отклоняются, плечо не используется.

### Счета Bybit Testnet

| Счёт | API | Назначение |
|---|---|---|
| Единый торговый (`UNIFIED`) | `/v5/account/wallet-balance` | торговля spot и linear, маржа, оценка в USD, средства в ордерах |
| Финансирования (`FUND`) | `/v5/asset/transfer/query-account-coins-balance` | хранение, депозиты и выводы, P2P, фиат, конвертация в фиат |

При `"testnet_asset_management": true` во вкладке Testnet доступны:

- **Перевод** между `UNIFIED` и `FUND` любой монеты с проверкой доступного
  остатка (`/v5/asset/transfer/inter-transfer`). Выводов с биржи нет.
- **Конвертация** через Bybit Convert: котировка на 15 секунд, затем ввод
  `CONFIRM`; каждая котировка используется один раз. Направления в фиат
  Bybit предлагает только на счёте финансирования; на Testnet у фиатных
  пар часто нет ликвидности, и Bybit отклоняет котировку.

Fiat-Convert API Bybit доступен только брокерам, поэтому фиатные балансы
показываются из счёта финансирования. `python3 -m argus --testnet-status`
выводит оба счёта в JSON.

Запуск анализа выполняется в фоне, журнал отображается на главной странице.
Изменяющие запросы принимаются только как JSON с проверкой `Origin` и
CSRF-токеном. Повторная отправка одного `orderLinkId` из веба блокируется.
Одновременно с веб-анализом не запускайте второй экземпляр `python3 -m argus`.

### Вход по паролю и доступ через домен

Вход реализован в ARGUS (`argus/auth.py`): пароль хранится только как хэш
scrypt в `data/web_auth.json` (права 600, вне Git), сессия — cookie
`HttpOnly; SameSite=Strict` (`Secure` для https) на 12 часов, не больше
2 часов простоя. После 5 неверных попыток адрес блокируется на 15 минут.

```bash
python3 -m argus.auth set-password          # пароль спросит сам, ≥10 символов
python3 -m argus.auth status
python3 -m argus.web --public-origin https://example.com
```

Если учётные данные заданы, вход требуется и локально. Без пароля
`--public-origin` не запустится. После смены пароля перезапустите сервер.
В nginx достаточно `proxy_pass http://127.0.0.1:8765;` и
`proxy_set_header X-Real-IP $remote_addr;` (адрес клиента для блокировки),
`Host` не переопределяйте, `auth_basic` не нужен.

## Настройка `.env`

Публичные рыночные данные Bybit ключей не требуют. Ключи нужны только
для testnet-проверки и testnet-ордеров.

Создайте `.env` из примера:

```bash
cp .env.example .env
```

Предпочтительный формат:

```env
BYBIT_TESTNET_API_KEY=ваш_ключ
BYBIT_TESTNET_API_SECRET=ваш_secret
```

Поддерживается и альтернативный формат:

```env
BYBIT_TESTNET=true
BYBIT_API_KEY=ваш_ключ
BYBIT_API_SECRET=ваш_secret
```

Файл `.env` уже в `.gitignore`. Не коммитьте его и не присылайте ключи в чат.
Если у testnet-ключа включена IP-привязка, добавьте текущий публичный IP
в белый список ключа в кабинете Bybit.

## Конфигурация `config/core.json`

Основные блоки:

### Рынки и данные

- `markets.spot` — только BTCUSDT, ETHUSDT, SOLUSDT (активные решения);
  `markets.linear` — сбор данных linear, в решения не попадает.
- `interval_minutes` — базовый таймфрейм анализа, по умолчанию 5 минут.
- `candle_limit` — сколько свечей загружать, допустимо 50–999. Сейчас 500:
  этого хватает на индикаторы и историю для бэктеста на 4ч-свечах.
- `funding_limit`, `open_interest_limit` — глубина истории производных.
- `timeframes` — дополнительные таймфреймы, по умолчанию `[60, 240]`.
- `database` — путь к SQLite, по умолчанию `data/argus.sqlite3`.
- `reports_directory` — папка отчётов, по умолчанию `reports`.

### Защитные ограничения

Эти значения проверяются кодом:

- `trading_mode` должен быть `"paper"`.
- `live_execution` должен быть `false`.
- `max_leverage` должен быть `1`.
- `testnet_execution` — `false` по умолчанию; `true` разрешает только
  testnet-исполнение с подтверждением.
- `testnet_asset_management` — `false` по умолчанию; `true` разрешает
  переводы между счетами и конвертацию на Testnet из веб-интерфейса.

### Риск `risk`

- `risk_per_trade` — доля капитала на сделку, 0,5%.
- `max_position_share` — максимальная доля капитала в одной позиции, 20%.
- `max_open_positions` — максимум одновременно открытых позиций и заявок (3).
- `daily_loss_limit` — дневной стоп 2%; `weekly_loss_limit` — недельный 5%; `monthly_loss_limit` — месячный 10%; `max_drawdown_limit` — максимальная просадка 10%.
- `max_total_exposure` — суммарная экспозиция 30% (BTC/ETH/SOL коррелированы).
- `max_spread` — лимит спреда 0,10%; `slippage` — оценка проскальзывания; `max_slippage` — лимит 0,20%.
- `max_data_age_seconds` — максимальный возраст рыночных данных при решении, 10 с.
- `min_reward_risk` — минимальное соотношение прибыль/риск после издержек.
- `spot_fee`, `linear_fee` — комиссии Bybit; сверьте со своим тарифом.
- `min_order_value` — минимальная стоимость ордера.

Конфиг не может ослабить жёсткие потолки из `argus/risk.py`: значения выше
лимитов ТЗ (0,5% риск, 20% позиция, 2% день, 5% неделя, 10% просадка,
30% экспозиция, 0,10% спред, 0,20% проскальзывание, 10 с данные) будут
отклонены.

### Капитал и агенты

- `paper_equity` — стартовый виртуальный капитал, сейчас 1000 USD.
- `agents.enabled` — включать ли агентов.
- `agents.models.macro`, `news`, `technical`, `quant`, `critic`, `aggregator` — модели Mozg CLI для шести ролей (старые `analyst`/`critic`/`verifier` поддерживаются как fallback).
  Список доступных моделей: `mozg models`. Формат обычно
  `mori/openai/gpt-6.3-astra`.
- `agents.daily_cost_limit_usd`, `agents.cost_per_call_usd` — дневной лимит расходов LLM и оценка стоимости вызова; расходы пишутся в `llm_usage`.
- `agents.llm_fallback = "gigachat"` — резервный бэкенд при ошибке Mozg CLI (токен берётся из `GIGACHAT_TOKEN`, URL можно задать `GIGACHAT_URL`).
- `agents.timeout_seconds` — таймаут одного вызова агента.
- `agents.max_proposals` — максимум идей от Аналитика.

### Paper trading и бэктест

- `paper.evaluation_interval_minutes` — таймфрейм проверки заявок и позиций.
- `paper.evaluation_limit` — глубина истории для проверки.
- `paper.pending_ttl_hours` — сколько ждать исполнения лимитной заявки.
- `paper.min_calibration_samples` — минимум сделок для вывода о калибровке.
- `backtest.interval_minutes` — таймфрейм бэктеста, сейчас 240 минут.
- `backtest.history_limit` — сколько свечей брать для истории.
- `backtest.min_history` — минимум свечей для запуска.
- `backtest.horizon_minutes` — горизонт сделки в минутах, 1–240 (по умолчанию 240 = 4 ч).
- `backtest.funding_rate` — оценка funding для linear в бэктесте.
- `backtest.spread_bps`, `execution_delay_bars`, `max_participation_rate`, `walk_forward_train_bars`, `walk_forward_test_bars` — спред, задержка исполнения, доля объёма свечи и окна walk-forward.

### Лаборатория стратегий

- `argus/benchmarks.py` — бенчмарки `no_trade`, `buy_and_hold`, `simple_strategy`, `no_ai` и рейтинг по итоговому капиталу.
- `argus/experiments.py` — регистрация всех запусков бэктеста в таблице `experiments` (включая неудачные) с версиями кода, данных и конфига; `multiple_testing_correction` считает поправку Bonferroni.
- `argus/champion.py` — предложения challenger (`challenger_proposals`) и смена чемпиона (`strategy_state`) только при улучшении метрики и подтверждении владельца `CONFIRM`.
- `argus/decision.py` — объяснимое решение (`BUY/SELL/HOLD/REDUCE/EXIT/WAIT/NO_TRADE`), EV/нижняя оценка EV, проверка свежести данных (10 с) и риск-лимитов, отчёт «за/против» и сохранение в `trade_decisions`/`risk_checks`.
- `argus/intents.py` — `order_intents` с уникальным `intent_id` и `executions`: повторная обработка сигнала не создаёт дубликат; paper и testnet перепроверяют риск перед исполнением (`risk_checks`, стадия `preexecute`).
- `argus/kill_switch.py` — ручной и автоматический kill switch (убытки, потеря связи, расхождение позиций, повреждение данных); новые входы блокируются, аудит пишется в `audit_log`. CLI: `python3 -m argus.maintenance kill-switch [--action status|enable|disable] [--reason manual] [--actor owner] [--confirm CONFIRM]`.
- `argus/memory.py` — снимки данных (`data_snapshots`), версии моделей (`model_versions`) и `similar_cases` — поиск похожих случаев по числовым признакам только среди записей с `available_at_ms <= as_of_ms` (без pgvector; векторный индекс — по решению владельца).
- Уведомления: опциональный блок `notifications.telegram` (`enabled`, `chat_id`, `token_env` по умолчанию `TELEGRAM_BOT_TOKEN`); токен берётся из окружения и не пишется в логи/аудит. По умолчанию уведомления выключены.

### Состояние в панели
- Раздел «Состояние коллекторов и качество данных» показывает health-check (БД, диск, бэкапы), свежесть свечей, сделок, стакана, тикеров, новостей и FRED, профили источников, пропуски и выбросы.
- JSON: `GET /api/quality` и `GET /api/health` (доступны после входа, если панель защищена паролем).

### Приёмка этапа 1 (72 часа)
1. Запустить поток (в tmux/screen): `python3 -m argus.stream --config config/core.json` — по умолчанию переподключается без лимита; `--max-reconnects N` задаёт лимит.
2. Поставить cron на сбор свечей/новостей каждые 5 минут: `*/5 * * * * cd /home/user1/argus-core && .venv/bin/python -m argus --config config/core.json --no-agents >> logs/cron.log 2>&1`.
3. После 72 часов: `python3 -m argus.maintenance acceptance --hours 72` — JSON-проверка пропусков свечей, дублей и наличия потока; код возврата 0 при успехе.

### Обслуживание, логи и архив
- `python3 -m argus.maintenance health` — JSON-проверка БД, свободного места, качества данных и бэкапов.
- `python3 -m argus.maintenance backup` — бэкап SQLite в `backups/` с проверкой целостности и пробным восстановлением.
- `python3 -m argus.maintenance restore <копия> <цель>` — восстановление и проверка.
- `python3 -m argus.maintenance retention` — удаление сделок/стакана/тикеров старше `stream_retention_days`.
- `python3 -m argus.maintenance archive` — выгрузка истории в Parquet (`data/archive/`); требует optional extra: `.venv/bin/pip install -e '.[dev,archive]'`.
- LightGBM для сравнения моделей (`ANL-04`) — optional extra: `.venv/bin/pip install -e '.[dev,ml]'`; без него работают правила и логистическая регрессия.
- Структурированные JSON-логи пишутся в `logs/argus.jsonl` с ротацией; секреты маскируются.

### Новости, валюты, индексы

- `news.feeds` — RSS/Atom-источники (СМИ, SEC, CFTC, ФРС), `limit_per_feed`, `report_limit`.
- `news.bybit_announcements` — объявления Bybit через официальный публичный API (`enabled`, `locale`, `limit`).
- `macro` — ряды FRED (`DFF`, `CPIAUCSL`, `PCEPI`, `PAYEMS`, `DGS10`), `observation_start`, `realtime_start`, `realtime_end`. Ключ `FRED_API_KEY` — в `.env` (см. `.env.example`); сохраняются все пересмотры (vintages).
- `quality` — пороги проверки качества: `outlier_percent`, `stale_after_intervals`, `stream_stale_after_seconds`. Результат попадает в раздел «Качество данных» JSON/Markdown-отчёта: пропуски, выбросы, устаревшие ряды, кластеры перепечаток и профили источников.
- `maintenance` — срок хранения сырых потока (`stream_retention_days`, по умолчанию 30 дней), `min_free_mb`, каталоги бэкапов/архива/логов и ротация логов.
- `currencies.base`, `currencies.quotes` — базовая валюта и список котировок.
- `indices.symbols` — тикеры индексов CNBC (`.SPX`, `.IXIC`, `.DJI`).

## Результаты

- `data/argus.sqlite3` — свечи, funding, открытый интерес, новости,
  курсы, индексы, paper-счета и позиции.
- `reports/market_*.json` — полный машиночитаемый отчёт.
- `reports/market_*.md` — отчёт для человека.
- `reports/paper_monthly_YYYY-MM.md` — месячная сводка paper trading
  и калибровки уверенности.

В отчёте есть рыночные метрики, признаки, сигналы агентов, paper-позиции,
результаты бэктеста, новости, валюты, индексы и ошибки источников.

## Bybit Testnet

1. Заполните `.env` и при необходимости белый список IP.
2. Проверьте подключение и баланс:

```bash
python3 -m argus --testnet-status
```

Ожидается `"api_ok": true` и список ненулевых балансов. Ключи и secret
не выводятся.

3. Убедитесь, что paper trading даёт достаточно закрытых сделок и
   положительную статистику.
4. Включите в `config/core.json`:

```json
"testnet_execution": true
```

5. Запустите онлайн-прогон с исполнением:

```bash
python3 -m argus --testnet-execute
```

Система покажет параметры каждого одобренного сигнала и попросит ввести
`CONFIRM`. Любой другой ответ пропускает ордер. Исполняются только спотовые
покупки BTCUSDT, ETHUSDT и SOLUSDT: данные linear собираются и хранятся, но
в решения, paper и testnet не попадают. Mainnet-адрес в клиенте не предусмотрен.

## Проверка и ограничения

```bash
python3 -m venv .venv && .venv/bin/pip install -e '.[dev]'
.venv/bin/pytest
.venv/bin/ruff check .
.venv/bin/mypy
node --check argus/static/app.js
```

Ограничения текущей версии:

- Бэктест проверяет детерминированную трендовую стратегию, а не точную
  копию решений LLM-агентов.
- Testnet по ликвидности и инструментам может отличаться от mainnet.
- Сигналы ИИ и бумажная статистика не являются финансовой рекомендацией.
- Реальное исполнение на mainnet пока не включено.
