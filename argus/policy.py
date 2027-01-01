"""Границы MVP: только спот BTCUSDT, ETHUSDT, SOLUSDT.

Данные linear (funding, open interest), курсы валют и индексы собираются
и хранятся, но в решения, paper и testnet не попадают.
"""

ACTIVE_CATEGORY = "spot"
ACTIVE_SIDE = "buy"
ACTIVE_SYMBOLS = ("BTCUSDT", "ETHUSDT", "SOLUSDT")
TIME_HORIZON_SECONDS = 14400
FROZEN_MESSAGE = (
    "Деривативы заморожены: допускается только спот "
    "BTCUSDT, ETHUSDT, SOLUSDT"
)


def is_active(symbol: object, category: object) -> bool:
    return category == ACTIVE_CATEGORY and symbol in ACTIVE_SYMBOLS


def is_tradable(symbol: object, category: object, side: object) -> bool:
    return is_active(symbol, category) and side == ACTIVE_SIDE


def require_tradable(symbol: object, category: object, side: object) -> None:
    if not is_tradable(symbol, category, side):
        raise ValueError(FROZEN_MESSAGE)
