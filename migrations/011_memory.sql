CREATE TABLE IF NOT EXISTS data_snapshots (
    snapshot_id TEXT PRIMARY KEY,
    created_at_ms INTEGER NOT NULL,
    available_at_ms INTEGER NOT NULL,
    symbol TEXT NOT NULL,
    category TEXT NOT NULL,
    payload TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_data_snapshots_available
    ON data_snapshots (available_at_ms, created_at_ms);

CREATE TABLE IF NOT EXISTS model_versions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    model_name TEXT NOT NULL,
    version TEXT NOT NULL,
    created_at_ms INTEGER NOT NULL,
    parameters TEXT NOT NULL DEFAULT '{}',
    metrics TEXT NOT NULL DEFAULT '{}',
    UNIQUE (model_name, version)
);
