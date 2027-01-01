CREATE TABLE IF NOT EXISTS experiments (
    experiment_id TEXT PRIMARY KEY,
    created_at_ms INTEGER NOT NULL,
    strategy TEXT NOT NULL,
    status TEXT NOT NULL,
    code_version TEXT NOT NULL,
    data_version TEXT NOT NULL,
    config_hash TEXT NOT NULL,
    parameters TEXT NOT NULL,
    metrics TEXT NOT NULL,
    error TEXT NOT NULL DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_experiments_created
    ON experiments (created_at_ms, experiment_id);

CREATE TABLE IF NOT EXISTS challenger_proposals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    experiment_id TEXT NOT NULL,
    metrics TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    created_at_ms INTEGER NOT NULL,
    decided_at_ms INTEGER,
    decided_by TEXT,
    reason TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS strategy_state (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    champion_name TEXT NOT NULL,
    experiment_id TEXT NOT NULL,
    metrics TEXT NOT NULL,
    approved_by TEXT NOT NULL,
    updated_at_ms INTEGER NOT NULL
);
