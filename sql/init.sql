-- Reference schema. The Python scripts also create it on demand (retrieval/db.py ensure_schema),
-- so they work against any PostgreSQL with pgvector, not only a fresh Compose volume.
CREATE EXTENSION IF NOT EXISTS vector;
CREATE TABLE IF NOT EXISTS document_chunks (
    id             bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    chunk_text     text        NOT NULL,
    embedding      vector(768) NOT NULL,
    filename       text        NOT NULL,
    source_id      text        NOT NULL,
    split_strategy text        NOT NULL CHECK (split_strategy IN ('fixed', 'sentence', 'paragraph')),
    created_at     timestamptz NOT NULL DEFAULT now(),
    content_hash   text        NOT NULL,
    chunk_index    integer     NOT NULL,
    page_number    integer,
    chunker_version integer    NOT NULL DEFAULT 1,
    UNIQUE (source_id, split_strategy, chunk_index)
);
CREATE INDEX IF NOT EXISTS document_chunks_source_id_idx ON document_chunks (source_id);
