-- DATA-01…03: сделки, стакан (снимки и дельты) и тикеры спота.

CREATE TABLE IF NOT EXISTS trades (
    symbol TEXT NOT NULL,
    trade_id TEXT NOT NULL,
    side TEXT NOT NULL,
    price TEXT NOT NULL,
    quantity TEXT NOT NULL,
    timestamp_ms INTEGER NOT NULL,
    occurred_at_ms INTEGER NOT NULL,
    published_at_ms INTEGER NOT NULL,
    received_at_ms INTEGER NOT NULL,
    available_at_ms INTEGER NOT NULL,

    PRIMARY KEY (symbol, trade_id)
);

CREATE INDEX IF NOT EXISTS idx_trades_symbol_ts
    ON trades (symbol, timestamp_ms);

CREATE TABLE IF NOT EXISTS orderbook_events (
    symbol TEXT NOT NULL,
    timestamp_ms INTEGER NOT NULL,
    update_id INTEGER NOT NULL,
    kind TEXT NOT NULL,
    bids TEXT NOT NULL,
    asks TEXT NOT NULL,
    occurred_at_ms INTEGER NOT NULL,
    published_at_ms INTEGER NOT NULL,
    received_at_ms INTEGER NOT NULL,
    available_at_ms INTEGER NOT NULL,

    PRIMARY KEY (symbol, timestamp_ms, update_id, kind)
);

CREATE TABLE IF NOT EXISTS tickers (
    symbol TEXT NOT NULL,
    timestamp_ms INTEGER NOT NULL,
    last_price TEXT NOT NULL,
    bid_price TEXT,
    bid_size TEXT,
    ask_price TEXT,
    ask_size TEXT,
    volume_24h TEXT NOT NULL,
    turnover_24h TEXT NOT NULL,
    high_24h TEXT,
    low_24h TEXT,
    change_24h_percent TEXT NOT NULL,
    occurred_at_ms INTEGER NOT NULL,
    published_at_ms INTEGER NOT NULL,
    received_at_ms INTEGER NOT NULL,
    available_at_ms INTEGER NOT NULL,

    PRIMARY KEY (symbol, timestamp_ms)
);
