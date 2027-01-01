# ARGUS CORE — правила для ИИ-агентов разработки

Полное техническое задание — `TZ.md`. Прочитай его целиком перед планированием и перечитывай нужный раздел перед каждой задачей. При расхождении этого файла и `TZ.md` прав `TZ.md`; сообщи о расхождении.

## Суть проекта

Локальная система для одного владельца (капитал 100–1000 $): собирает данные Bybit и новости, считает признаки, проверяет гипотезы бэктестом, формирует объяснимые рекомендации и исполняет их **только в paper-режиме** или в песочнице **Bybit Testnet**. Цель MVP — честно измерить, есть ли положительное матожидание после всех издержек. `NO_TRADE` — нормальный результат.

MVP: спот BTCUSDT, ETHUSDT, SOLUSDT, горизонт 4 ч. Linear-фьючерсы, курсы валют и индексы **заморожены**: код сохраняется, в решения не идут (`TZ.md`, разделы 1 и 13).

## Порядок работы

1. Работай только над **текущим этапом** из раздела 10 `TZ.md` (сейчас — этап 1). Где остановились и какая задача следующая — `ROADMAP.md`; начинай с неё.
2. Кратко опиши план и список файлов, затем сразу выполняй его. Останавливайся и спрашивай владельца только при `[УТОЧНИТЬ]`, новой зависимости, выходе за MVP или риске для `SAFE-*`.
3. Маленькие задачи: код → тесты → проверки (см. «Команды») → краткий отчёт.
4. Развивай существующий код эволюционно, не переписывай модули с нуля. Новую зависимость вводи, только если требование без неё не выполнить, и с согласия владельца.
5. Пункты `[УТОЧНИТЬ]` спрашивай у владельца, когда они становятся нужны; ответ не придумывай.
6. Не добавляй технологии и функции вне MVP без согласия (список вне MVP — `TZ.md`, разделы 1 и 13).
7. API бирж и библиотек проверяй по официальной документации, не по памяти.
8. Принятые решения записывай в раздел 14 `TZ.md`; статусы требований — `[x]` / `[~]` / `[ ]` в разделах 6 и 10 `TZ.md`. После каждой задачи обнови `ROADMAP.md`: статус, журнал выполненного, следующий шаг и его план.
9. Git: коммит после каждой завершённой задачи, перед коммитом — полный прогон тестов. Автор: `killaexist <sashaolegovitchz564@gmail.com>`; глобально он не задан, поэтому передавай его через `git -c user.name=… -c user.email=… commit`. Push — только по просьбе владельца.

## Запрещено

- Писать код отправки ордеров на mainnet, вывода средств или любых операций с настоящими деньгами (`SAFE-01`). Подписанный клиент работает только с `api-testnet.bybit.com`.
- Давать LLM-агентам доступ к ключам, файлам проекта, исполнению, лимитам или стратегиям (`SAFE-02`).
- Ослаблять правила `SAFE-*`, лимиты `RISK-*` и потолки `HARD_CAPS` в `argus/risk.py`; разрешено только ужесточать.
- Включать testnet-действия без ручного `CONFIRM`, флага в конфиге, CSRF и проверки `Origin` (`SAFE-10`).
- Разрешать плечо больше 1x (`SAFE-11`).
- Читать, выводить или коммитить секреты из `.env` и `data/web_auth.json`.
- Отключать или удалять тесты, чтобы они «прошли». Тесты не обращаются к реальным внешним API (`NFR-05`).

## Команды

```bash
python3 -m argus                     # сбор данных и отчёт
python3 -m argus --offline           # анализ по сохранённым данным
python3 -m argus --testnet-status    # счета Bybit Testnet в JSON
python3 -m argus.web                 # панель http://127.0.0.1:8765
python3 -m argus.web --public-origin https://домен   # за TLS-прокси, требует пароль
python3 -m argus.auth set-password   # пароль панели (хэш в data/web_auth.json)
python3 -m argus.maintenance health   # health-check (БД, диск, качество, бэкапы)
python3 -m argus.maintenance backup   # бэкап БД с проверкой восстановления
python3 -m argus.maintenance retention  # очистка старого потока
python3 -m argus.maintenance archive  # Parquet-архив (нужен extra archive)
python3 -m argus.maintenance acceptance --hours 72  # проверка 72-часовой приёмки
python3 -m argus.maintenance kill-switch  # статус kill switch
python3 -m argus.maintenance kill-switch --action enable --reason manual --actor owner
python3 -m argus.maintenance kill-switch --action disable --actor owner --confirm CONFIRM
.venv/bin/pytest
.venv/bin/ruff check .
.venv/bin/mypy
node --check argus/static/app.js
```

Dev-инструменты ставятся в `.venv` (системный Python остаётся без зависимостей):
```bash
python3 -m venv .venv && .venv/bin/pip install -e '.[dev]'
# Parquet-архив (опционально): .venv/bin/pip install -e '.[dev,archive]'
# LightGBM для ANL-04 (опционально): .venv/bin/pip install -e '.[dev,ml]'
```
Проверки перед коммитом: `.venv/bin/pytest`, `.venv/bin/ruff check .`, `.venv/bin/mypy`, `node --check argus/static/app.js`.

## Структура (текущая)

Пакет `argus/`, модульный монолит. Куда расти по модулям ТЗ — таблица в разделе 5 `TZ.md`.

- `bybit.py` — публичное API Bybit (kline, funding, open interest, сделки, стакан, тикеры)
- `websocket.py`, `stream.py`, `orderbook.py` — потоковый сбор по WebSocket с REST-догрузкой пропусков и локальный стакан
- `external.py` — RSS/Atom-новости и объявления Bybit, FRED с vintages, курсы валют, фондовые индексы
- `domain.py` — dataclass-модели и их валидация
- `storage.py` — SQLite-репозиторий; схема в версионированных миграциях `migrations/` (`migrations.py`)
- `logs.py`, `backup.py`, `retention.py`, `archive.py`, `health.py`, `maintenance.py` — JSONL-логи с маскировкой, бэкап/восстановление, срок хранения потока, Parquet-архив, health-check и CLI обслуживания
- `analytics.py` — базовые метрики и анализ деривативов
- `indicators.py` — RSI, ATR, EMA, SMA, MACD, VWAP, Bollinger, ADX, волатильность
- `microstructure.py`, `regime.py`, `models.py` — спред/дисбаланс/CVD/проскальзывание, режим рынка, правила, логистическая регрессия и LightGBM (extra `ml`)
- `decision.py` — Decision Engine: `BUY/SELL/HOLD/REDUCE/EXIT/WAIT/NO_TRADE`, EV и нижняя оценка EV, свежесть данных, отчёт решения и сохранение в `trade_decisions`/`risk_checks`
- `intents.py` — уникальные `order_intents` (`intent_id`), повторная risk-проверка перед исполнением, сохранение `executions`
- `kill_switch.py` — kill switch (ручной/автоматические триггеры), безопасная блокировка входов, аудит
- `notifications.py` — опциональные Telegram-уведомления без новых зависимостей и утечки токена
- `risk.py` — детерминированный Risk Engine, `HARD_CAPS`, размер позиции
- `agents.py` — `LLMClient` (Mozg CLI, резерв GigaChat), 6 агентов (`macro`, `news`, `technical`, `quant`, `critic`, `aggregator`), контракт раздела 7, дневной лимит расходов и хранение отчётов
- `memory.py` — снимки данных, версии моделей, поиск похожих случаев по числовым признакам без будущих данных (`available_at_ms <= as_of_ms`)
- `isolation.py` — окружение агентов по белому списку и очистка секретов для дочерних процессов
- `policy.py` — активная вселенная MVP: спот BTC/ETH/SOL, только `buy`; linear и внешние ряды заморожены
- `paper.py` — paper trading, виртуальный портфель, месячные отчёты
- `backtest.py`, `performance.py` — бэктест, walk-forward/holdout, Monte Carlo, стресс-тесты, EV, метрики и калибровка уверенности
- `benchmarks.py` — сравнение стратегий с no-trade, Buy & Hold, простой стратегией и вариантом без ИИ
- `experiments.py` — реестр экспериментов (включая неудачные), фингерпринты данных/конфига, поправка на множественное тестирование
- `champion.py` — Champion/Challenger с подтверждением владельца (`CONFIRM`)
- `reports.py` — отчёты JSON/Markdown в `reports/`
- `quality.py` — проверки пропусков/выбросов/устаревания, профили источников и кластеры перепечаток
- `config.py` — загрузка и защитная проверка `config/core.json`
- `bybit_auth.py` — подписанный клиент только Bybit Testnet
- `execution.py` — лимитные testnet-ордера после `CONFIRM`
- `assets.py` — счета UNIFIED/FUND, переводы и конвертация testnet
- `web.py`, `static/` — панель: просмотр, фоновый анализ, testnet-действия
- `auth.py` — вход по паролю (scrypt, cookie-сессии, блокировка перебора)

## Известные факты и ловушки

- Счёт финансирования в API Bybit называется `FUND`, а не `FUNDING`. Fiat-Convert API доступен только брокерам; фиат виден в балансе `FUND` и в каталоге Convert.
- Конвертация в фиат — только со счёта `FUND`; на Testnet у фиатных пар обычно нет ликвидности.
- `mozg run` запускается только через `MozgClient`: пустой временный каталог, `--pure`, без `--auto`, окружение из `agent_environment()`. Не передавай агенту файлы проекта (`-f`) и не загружай секреты в `os.environ`: для ключей Bybit есть `BybitTestnetClient.from_env_file()`.
- CSRF-токен привязан к сессии входа; без пароля — к запуску сервера. После перезапуска страницу нужно обновить.
- Целевое железо — 2 ядра / 3 ГБ RAM (`NFR-02`): не добавляй тяжёлые сервисы (PostgreSQL, Redis, Prefect) без решения владельца.
