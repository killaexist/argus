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
- Новости из RSS-лент, курсы валют и фондовые индексы
- Хранение в SQLite (`data/argus.sqlite3`)

## Запуск

```bash
python3 -m argus
python3 -m argus --offline
```

## Тесты

```bash
python3 -m unittest discover -s tests
```
