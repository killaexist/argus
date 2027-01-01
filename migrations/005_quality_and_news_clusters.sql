ALTER TABLE news ADD COLUMN source_type TEXT NOT NULL DEFAULT 'unknown';
ALTER TABLE news ADD COLUMN source_reliability TEXT NOT NULL DEFAULT 'low';
ALTER TABLE news ADD COLUMN verified INTEGER NOT NULL DEFAULT 0;
ALTER TABLE news ADD COLUMN cluster_key TEXT NOT NULL DEFAULT '';

CREATE TABLE IF NOT EXISTS news_clusters (
    cluster_key TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    article_count INTEGER NOT NULL,
    source_count INTEGER NOT NULL,
    sources TEXT NOT NULL,
    confirmation_count INTEGER NOT NULL DEFAULT 1,
    verified INTEGER NOT NULL DEFAULT 0,
    first_published_at_ms INTEGER NOT NULL,
    last_published_at_ms INTEGER NOT NULL
);

UPDATE news
SET source_type = 'regulator', source_reliability = 'high', verified = 1
WHERE source IN ('sec', 'cftc', 'federalreserve');

UPDATE news
SET source_type = 'exchange', source_reliability = 'high', verified = 1
WHERE source = 'bybit-announcements';

UPDATE news
SET source_type = 'media', source_reliability = 'medium', verified = 0
WHERE source IN ('news.bitcoin.com', 'ambcrypto');
