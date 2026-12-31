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
