-- DATA-06: четыре UTC-метки у каждой записи собранных данных.
-- occurred_at_ms — время события; published_at_ms — публикация источником;
-- received_at_ms — приём коллектором; available_at_ms — допустимость в решениях.

ALTER TABLE candles ADD COLUMN occurred_at_ms INTEGER NOT NULL DEFAULT 0;
ALTER TABLE candles ADD COLUMN published_at_ms INTEGER NOT NULL DEFAULT 0;
ALTER TABLE candles ADD COLUMN received_at_ms INTEGER NOT NULL DEFAULT 0;
ALTER TABLE candles ADD COLUMN available_at_ms INTEGER NOT NULL DEFAULT 0;

UPDATE candles SET
    occurred_at_ms = timestamp_ms,
    published_at_ms = timestamp_ms + interval * 60000,
    received_at_ms = timestamp_ms + interval * 60000,
    available_at_ms = timestamp_ms + interval * 60000;

ALTER TABLE funding_rates ADD COLUMN occurred_at_ms INTEGER NOT NULL DEFAULT 0;
ALTER TABLE funding_rates ADD COLUMN published_at_ms INTEGER NOT NULL DEFAULT 0;
ALTER TABLE funding_rates ADD COLUMN received_at_ms INTEGER NOT NULL DEFAULT 0;
ALTER TABLE funding_rates ADD COLUMN available_at_ms INTEGER NOT NULL DEFAULT 0;

UPDATE funding_rates SET
    occurred_at_ms = timestamp_ms,
    published_at_ms = timestamp_ms,
    received_at_ms = timestamp_ms,
    available_at_ms = timestamp_ms;

ALTER TABLE open_interest ADD COLUMN occurred_at_ms INTEGER NOT NULL DEFAULT 0;
ALTER TABLE open_interest ADD COLUMN published_at_ms INTEGER NOT NULL DEFAULT 0;
ALTER TABLE open_interest ADD COLUMN received_at_ms INTEGER NOT NULL DEFAULT 0;
ALTER TABLE open_interest ADD COLUMN available_at_ms INTEGER NOT NULL DEFAULT 0;

UPDATE open_interest SET
    occurred_at_ms = timestamp_ms,
    published_at_ms = timestamp_ms,
    received_at_ms = timestamp_ms,
    available_at_ms = timestamp_ms;

ALTER TABLE news ADD COLUMN occurred_at_ms INTEGER NOT NULL DEFAULT 0;
ALTER TABLE news ADD COLUMN received_at_ms INTEGER NOT NULL DEFAULT 0;
ALTER TABLE news ADD COLUMN available_at_ms INTEGER NOT NULL DEFAULT 0;

UPDATE news SET
    occurred_at_ms = published_at_ms,
    received_at_ms = fetched_at_ms,
    available_at_ms = fetched_at_ms;

ALTER TABLE currency_rates ADD COLUMN occurred_at_ms INTEGER NOT NULL DEFAULT 0;
ALTER TABLE currency_rates ADD COLUMN published_at_ms INTEGER NOT NULL DEFAULT 0;
ALTER TABLE currency_rates ADD COLUMN received_at_ms INTEGER NOT NULL DEFAULT 0;
ALTER TABLE currency_rates ADD COLUMN available_at_ms INTEGER NOT NULL DEFAULT 0;

UPDATE currency_rates SET
    occurred_at_ms = timestamp_ms,
    published_at_ms = timestamp_ms,
    received_at_ms = timestamp_ms,
    available_at_ms = timestamp_ms;

ALTER TABLE market_indices ADD COLUMN occurred_at_ms INTEGER NOT NULL DEFAULT 0;
ALTER TABLE market_indices ADD COLUMN published_at_ms INTEGER NOT NULL DEFAULT 0;
ALTER TABLE market_indices ADD COLUMN received_at_ms INTEGER NOT NULL DEFAULT 0;
ALTER TABLE market_indices ADD COLUMN available_at_ms INTEGER NOT NULL DEFAULT 0;

UPDATE market_indices SET
    occurred_at_ms = timestamp_ms,
    published_at_ms = timestamp_ms,
    received_at_ms = timestamp_ms,
    available_at_ms = timestamp_ms;
