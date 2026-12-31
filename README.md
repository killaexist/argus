# ARGUS CORE

Локальная платформа исследования криптовалютных рынков.

## Профиль

- CORE SOLO
- Python 3.12+
- Windows 11 + WSL2
- Bybit Spot + Linear (USDT perpetual), плечо строго 1x
- Paper only (реальное исполнение отключено)

## Данные

- Закрытые свечи spot и linear
- Funding rate и открытый интерес для linear
- RSI, ATR, EMA и тренд на 5 мин, 1 ч и 4 ч
- Риск-движок: комиссии, funding, лимиты убытка, горизонт до 14 дней
- ИИ-агенты через Mozg CLI: Аналитик → Критик → Проверяющий
- Paper trading, бэктест на 4ч-свечах, месячные отчёты и калибровка уверенности
- Bybit Testnet: подписанный клиент, лимитные ордера только после CONFIRM
- Новости из RSS-лент, курсы валют и фондовые индексы
- Хранение в SQLite (`data/argus.sqlite3`)

## Запуск

```bash
python3 -m argus
python3 -m argus --offline
python3 -m argus --offline --no-agents
```

Модели агентов задаются в `config/core.json` в блоке `agents.models`.

## Тесты

```bash
python3 -m unittest discover -s tests
```

## Bybit Testnet

Ключи хранятся в `.env` (`BYBIT_TESTNET_API_KEY`, `BYBIT_TESTNET_API_SECRET`).
Также поддерживаются `BYBIT_API_KEY`/`BYBIT_API_SECRET` при `BYBIT_TESTNET=true`.
Если у ключа включена IP-привязка, текущий IP должен быть в белом списке Bybit.

```bash
python3 -m argus --testnet-status
python3 -m argus --testnet-execute
```

Для отправки ордеров нужно включить `testnet_execution: true` в `config/core.json`
и вручную ввести `CONFIRM` по каждому ордеру. Mainnet отключён в коде.
