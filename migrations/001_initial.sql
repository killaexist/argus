-- Начальная схема ARGUS CORE: свечи, деривативы, новости, макро, paper trading.

CREATE TABLE IF NOT EXISTS candles (
    category TEXT NOT NULL DEFAULT 'spot',
    symbol TEXT NOT NULL,
    interval INTEGER NOT NULL,
    timestamp_ms INTEGER NOT NULL,
    open TEXT NOT NULL,
    high TEXT NOT NULL,
    low TEXT NOT NULL,
    close TEXT NOT NULL,
    volume TEXT NOT NULL,
    turnover TEXT NOT NULL,

    PRIMARY KEY (
        category,
        symbol,
        interval,
        timestamp_ms
    )
);

CREATE TABLE IF NOT EXISTS funding_rates (
    symbol TEXT NOT NULL,
    timestamp_ms INTEGER NOT NULL,
    rate TEXT NOT NULL,

    PRIMARY KEY (symbol, timestamp_ms)
);

CREATE TABLE IF NOT EXISTS open_interest (
    symbol TEXT NOT NULL,
    interval TEXT NOT NULL,
    timestamp_ms INTEGER NOT NULL,
    value TEXT NOT NULL,

    PRIMARY KEY (symbol, interval, timestamp_ms)
);

CREATE TABLE IF NOT EXISTS news (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source TEXT NOT NULL,
    title TEXT NOT NULL,
    link TEXT NOT NULL,
    summary TEXT NOT NULL,
    published_at_ms INTEGER NOT NULL,
    fetched_at_ms INTEGER NOT NULL,

    UNIQUE (source, link, title)
);

CREATE TABLE IF NOT EXISTS currency_rates (
    source TEXT NOT NULL,
    base TEXT NOT NULL,
    quote TEXT NOT NULL,
    timestamp_ms INTEGER NOT NULL,
    rate TEXT NOT NULL,

    PRIMARY KEY (source, base, quote, timestamp_ms)
);

CREATE TABLE IF NOT EXISTS market_indices (
    source TEXT NOT NULL,
    symbol TEXT NOT NULL,
    timestamp_ms INTEGER NOT NULL,
    name TEXT NOT NULL,
    price TEXT NOT NULL,
    change_percent REAL NOT NULL,
    as_of TEXT NOT NULL,

    PRIMARY KEY (source, symbol, timestamp_ms)
);

CREATE TABLE IF NOT EXISTS paper_account (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    initial_equity TEXT NOT NULL,
    created_at_ms INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS paper_positions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at_ms INTEGER NOT NULL,
    opened_at_ms INTEGER,
    closed_at_ms INTEGER,
    symbol TEXT NOT NULL,
    category TEXT NOT NULL,
    side TEXT NOT NULL,
    confidence TEXT NOT NULL,
    entry TEXT NOT NULL,
    stop TEXT NOT NULL,
    target TEXT NOT NULL,
    quantity TEXT NOT NULL,
    horizon_days INTEGER NOT NULL,
    funding_rate TEXT NOT NULL DEFAULT '0',
    fee_rate TEXT NOT NULL,
    slippage TEXT NOT NULL,
    status TEXT NOT NULL,
    exit_price TEXT,
    close_reason TEXT NOT NULL DEFAULT '',
    gross_pnl TEXT NOT NULL DEFAULT '0',
    fees TEXT NOT NULL DEFAULT '0',
    funding TEXT NOT NULL DEFAULT '0',
    net_pnl TEXT NOT NULL DEFAULT '0'
);
