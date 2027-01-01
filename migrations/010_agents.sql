CREATE TABLE IF NOT EXISTS agent_reports (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    report_id TEXT NOT NULL UNIQUE,
    role TEXT NOT NULL,
    agent_id TEXT NOT NULL,
    agent_version TEXT NOT NULL,
    asset TEXT NOT NULL,
    market TEXT NOT NULL,
    created_at_ms INTEGER NOT NULL,
    direction TEXT NOT NULL,
    uncertainty TEXT NOT NULL,
    recommendation TEXT NOT NULL,
    payload TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_agent_reports_created
    ON agent_reports (created_at_ms, id);

CREATE TABLE IF NOT EXISTS llm_usage (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at_ms INTEGER NOT NULL,
    day TEXT NOT NULL,
    role TEXT NOT NULL,
    model TEXT NOT NULL,
    cost_usd TEXT NOT NULL,
    success INTEGER NOT NULL DEFAULT 1
);

CREATE INDEX IF NOT EXISTS idx_llm_usage_created
    ON llm_usage (created_at_ms, id);
