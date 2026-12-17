-- Ppg.PureContent — db_purecontent catalog schema (central postgres-central-srv :5433)
-- Apply via: python -m purecontent init-db (idempotent, all DDL is IF NOT EXISTS)

CREATE TABLE IF NOT EXISTS sources (
    id           BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    kind         TEXT NOT NULL,                  -- yt_video | yt_playlist | yt_channel | book_dir | tg_channel
    ref          TEXT NOT NULL,                  -- url | path | tg id
    title        TEXT,
    enabled      BOOLEAN NOT NULL DEFAULT TRUE,
    meta         JSONB NOT NULL DEFAULT '{}',
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_seen_at TIMESTAMPTZ,
    UNIQUE (kind, ref)
);

CREATE TABLE IF NOT EXISTS items (
    id           BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    source_id    BIGINT NOT NULL REFERENCES sources(id) ON DELETE CASCADE,
    kind         TEXT NOT NULL,                  -- video | book | post
    ext_id       TEXT NOT NULL,                  -- yt video id | file path | tg msg_id
    title        TEXT,
    author       TEXT,
    lang         TEXT,
    duration_sec INT,
    pages        INT,
    published_at TIMESTAMPTZ,
    path         TEXT,
    size_bytes   BIGINT,
    sha256       TEXT,
    status       TEXT NOT NULL DEFAULT 'new',    -- new | extracting | extracted | summarized | failed | needs_ocr
    meta         JSONB NOT NULL DEFAULT '{}',
    fetched_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (source_id, ext_id)
);
CREATE INDEX IF NOT EXISTS items_source_idx ON items (source_id);
CREATE INDEX IF NOT EXISTS items_status_idx ON items (status);

CREATE TABLE IF NOT EXISTS chunks (
    id         BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    item_id    BIGINT NOT NULL REFERENCES items(id) ON DELETE CASCADE,
    seq        INT NOT NULL,
    kind       TEXT NOT NULL,                    -- transcript | chapter | post_text
    t_start_ms BIGINT,
    t_end_ms   BIGINT,
    heading    TEXT,                             -- chapter/section title when known
    text       TEXT NOT NULL,
    meta       JSONB NOT NULL DEFAULT '{}',
    UNIQUE (item_id, seq)
);
CREATE INDEX IF NOT EXISTS chunks_item_idx ON chunks (item_id);

CREATE TABLE IF NOT EXISTS media (
    id         BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    item_id    BIGINT NOT NULL REFERENCES items(id) ON DELETE CASCADE,
    kind       TEXT NOT NULL,                    -- frame | ...
    t_ms       BIGINT,
    path       TEXT NOT NULL,
    size_bytes BIGINT,
    meta       JSONB NOT NULL DEFAULT '{}',      -- ocr_text / ocr_error (FR-014)
    UNIQUE (item_id, path)
);
CREATE INDEX IF NOT EXISTS media_item_idx ON media (item_id);
ALTER TABLE media ADD COLUMN IF NOT EXISTS meta JSONB NOT NULL DEFAULT '{}';

CREATE TABLE IF NOT EXISTS summaries (
    id         BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    item_id    BIGINT NOT NULL REFERENCES items(id) ON DELETE CASCADE,
    level      TEXT NOT NULL,                    -- section | item
    seq        INT NOT NULL,
    model      TEXT,
    prompt     TEXT,
    text       TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (item_id, level, seq)
);
CREATE INDEX IF NOT EXISTS summaries_item_idx ON summaries (item_id);

CREATE TABLE IF NOT EXISTS runs (
    id          BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    kind        TEXT NOT NULL,                   -- ingest | extract | summarize | import
    source_id   BIGINT REFERENCES sources(id) ON DELETE SET NULL,
    item_id     BIGINT REFERENCES items(id) ON DELETE SET NULL,
    started_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    finished_at TIMESTAMPTZ,
    status      TEXT,                            -- running | ok | error
    stats       JSONB NOT NULL DEFAULT '{}',
    error       TEXT
);
CREATE INDEX IF NOT EXISTS runs_started_idx ON runs (started_at DESC);

-- FR-019: full-text search over chunk text (russian config)
ALTER TABLE chunks ADD COLUMN IF NOT EXISTS tsv tsvector
  GENERATED ALWAYS AS (to_tsvector('russian', text)) STORED;
CREATE INDEX IF NOT EXISTS chunks_tsv_idx ON chunks USING GIN (tsv);

-- FR-035: triage state orthogonal to processing status (inbox hub)
ALTER TABLE items ADD COLUMN IF NOT EXISTS triage TEXT NOT NULL DEFAULT 'inbox';
CREATE INDEX IF NOT EXISTS items_triage_idx ON items (triage, id DESC);
-- Backfill: already-processed items are 'done'; raw ones stay 'inbox'.
-- Idempotent by the triage='inbox' guard.
UPDATE items SET triage = 'done'
  WHERE triage = 'inbox' AND status IN ('extracted', 'summarized');
