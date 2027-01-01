CREATE TABLE IF NOT EXISTS macro_vintages (
    series_id TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT '',
    observation_date TEXT NOT NULL,
    realtime_start TEXT NOT NULL,
    realtime_end TEXT NOT NULL,
    value TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT 'fred',
    occurred_at_ms INTEGER NOT NULL,
    published_at_ms INTEGER NOT NULL,
    received_at_ms INTEGER NOT NULL,
    available_at_ms INTEGER NOT NULL,
    PRIMARY KEY (series_id, observation_date, realtime_start, realtime_end)
);

CREATE INDEX IF NOT EXISTS idx_macro_vintages_series_date
    ON macro_vintages (series_id, observation_date);
