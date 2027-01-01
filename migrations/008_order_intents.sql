ALTER TABLE paper_positions ADD COLUMN intent_id TEXT NOT NULL DEFAULT '';

CREATE TABLE IF NOT EXISTS order_intents (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    intent_id TEXT NOT NULL UNIQUE,
    created_at_ms INTEGER NOT NULL,
    updated_at_ms INTEGER NOT NULL,
    mode TEXT NOT NULL,
    symbol TEXT NOT NULL,
    category TEXT NOT NULL,
    side TEXT NOT NULL,
    entry TEXT NOT NULL,
    stop TEXT NOT NULL,
    target TEXT NOT NULL,
    quantity TEXT NOT NULL,
    horizon_minutes INTEGER NOT NULL,
    confidence TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    position_id INTEGER,
    order_link_id TEXT NOT NULL DEFAULT '',
    error TEXT NOT NULL DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_order_intents_created
    ON order_intents (created_at_ms, intent_id);

CREATE TABLE IF NOT EXISTS executions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    execution_id TEXT NOT NULL UNIQUE,
    intent_id TEXT NOT NULL,
    executed_at_ms INTEGER NOT NULL,
    price TEXT NOT NULL,
    quantity TEXT NOT NULL,
    fee TEXT NOT NULL DEFAULT '0',
    status TEXT NOT NULL,
    details TEXT NOT NULL DEFAULT '{}'
);

CREATE INDEX IF NOT EXISTS idx_executions_intent
    ON executions (intent_id, id);
