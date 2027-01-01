ALTER TABLE paper_positions ADD COLUMN horizon_minutes INTEGER NOT NULL DEFAULT 240;

UPDATE paper_positions
SET horizon_minutes = horizon_days * 1440
WHERE horizon_days > 0;

CREATE TABLE IF NOT EXISTS trade_decisions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    decision_id TEXT NOT NULL UNIQUE,
    created_at_ms INTEGER NOT NULL,
    symbol TEXT NOT NULL,
    category TEXT NOT NULL,
    action TEXT NOT NULL,
    confidence TEXT NOT NULL,
    horizon_minutes INTEGER NOT NULL,
    probability TEXT NOT NULL,
    expected_value TEXT NOT NULL,
    expected_value_lower TEXT NOT NULL,
    data_time_ms INTEGER,
    data_age_ms INTEGER,
    model_versions TEXT NOT NULL,
    sources TEXT NOT NULL,
    arguments_for TEXT NOT NULL,
    arguments_against TEXT NOT NULL,
    revision_conditions TEXT NOT NULL,
    risk_approved INTEGER NOT NULL DEFAULT 0,
    risk_reasons TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_trade_decisions_created
    ON trade_decisions (created_at_ms, decision_id);

CREATE TABLE IF NOT EXISTS risk_checks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    decision_id TEXT NOT NULL,
    checked_at_ms INTEGER NOT NULL,
    stage TEXT NOT NULL DEFAULT 'pretrade',
    approved INTEGER NOT NULL,
    quantity TEXT NOT NULL,
    position_value TEXT NOT NULL,
    max_loss TEXT NOT NULL,
    reasons TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_risk_checks_decision
    ON risk_checks (decision_id, id);

CREATE UNIQUE INDEX IF NOT EXISTS idx_risk_checks_unique_stage
    ON risk_checks (decision_id, stage);
