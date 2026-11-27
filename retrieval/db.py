"""PostgreSQL + pgvector storage: schema, versioned writes, and similarity search."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Sequence

import psycopg

from retrieval.config import CHUNKER_VERSION, EMBEDDING_DIM
from retrieval.errors import DatabaseError, StaleVersionError

SCHEMA_SQL = f"""
CREATE TABLE IF NOT EXISTS document_chunks (
    id             bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    chunk_text     text        NOT NULL,
    embedding      vector({EMBEDDING_DIM}) NOT NULL,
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
-- Tables created before chunker_version existed: their rows count as version 1.
ALTER TABLE document_chunks ADD COLUMN IF NOT EXISTS chunker_version integer NOT NULL DEFAULT 1;
CREATE INDEX IF NOT EXISTS document_chunks_source_id_idx ON document_chunks (source_id);
"""


# Search first fetches top_k * CANDIDATE_FACTOR rows (room for one copy per
# strategy) before removing near-duplicates, and widens the window CANDIDATE_GROWTH
# times over while duplicates leave fewer than top_k hits. Hits from different
# strategies sharing DUPLICATE_OVERLAP of their words are duplicates.
CANDIDATE_FACTOR = 3
CANDIDATE_GROWTH = 4
DUPLICATE_OVERLAP = 0.6


@dataclass(frozen=True)
class ChunkRow:
    """One chunk ready to insert: its text, embedding, position, and PDF page."""

    chunk_text: str
    embedding: Sequence[float]
    chunk_index: int
    page_number: int | None


@dataclass(frozen=True)
class SearchHit:
    """One search result with cosine similarity between its embedding and the query vector."""

    id: int
    filename: str
    source_id: str
    split_strategy: str
    chunk_index: int
    page_number: int | None
    chunk_text: str
    similarity: float


def connect(postgres_url: str) -> psycopg.Connection:
    """Open a connection, create the schema if needed, and register pgvector.

    The connection is in autocommit mode: reads finish immediately, so no
    transaction stays open (idle in transaction) while Gemini is called, and
    every ``conn.transaction()`` block is a real top-level transaction.
    """
    try:
        conn = psycopg.connect(postgres_url, connect_timeout=5, autocommit=True)
    except psycopg.OperationalError as exc:
        raise DatabaseError(_describe_connect_error(exc)) from exc
    except psycopg.Error as exc:  # e.g. malformed URL; its message may echo the URL
        raise DatabaseError("POSTGRES_URL is not a valid PostgreSQL connection string.") from exc
    try:
        # A waiting initializer must see the first initializer's commit on its next SELECT.
        conn.isolation_level = psycopg.IsolationLevel.READ_COMMITTED
        ensure_schema(conn)
        conn.isolation_level = None  # subsequent transactions use the server's configured default
        from pgvector.psycopg import register_vector

        register_vector(conn)
    except psycopg.Error as exc:
        conn.close()
        raise DatabaseError(f"Could not prepare the database schema: {exc.diag.message_primary or type(exc).__name__}.") from exc
    return conn


def _describe_connect_error(exc: psycopg.OperationalError) -> str:
    # Map to fixed messages; never echo the raw error, which can include connection details.
    text = str(exc).lower()
    if "password authentication failed" in text:
        return "PostgreSQL rejected the credentials in POSTGRES_URL."
    if "does not exist" in text:
        return "The database named in POSTGRES_URL does not exist."
    if "timeout" in text or "timed out" in text:
        return "Timed out connecting to PostgreSQL. Is the database running (docker compose up -d)?"
    return "Could not connect to PostgreSQL. Is the database running (docker compose up -d) and is POSTGRES_URL correct?"


# True when the table, its chunker_version column, and its index all exist. It
# reads only the catalog, so it never waits for other sessions' table locks.
SCHEMA_READY_SQL = """
SELECT to_regclass('document_chunks_source_id_idx') IS NOT NULL
   AND EXISTS (SELECT 1 FROM pg_attribute
               WHERE attrelid = to_regclass('document_chunks')
                 AND attname = 'chunker_version' AND NOT attisdropped)
"""


def ensure_schema(conn: psycopg.Connection) -> None:
    """Create the pgvector extension, the document_chunks table, and its index if missing.

    The DDL runs only when something is missing: ALTER TABLE (the migration)
    and CREATE INDEX take table locks even when there is nothing to do, and
    would make every search wait behind other sessions' open transactions.
    Concurrent first connections serialize initialization and recheck the
    catalog after acquiring the lock.
    """
    if conn.execute(SCHEMA_READY_SQL).fetchone()[0]:
        return
    with conn.transaction():
        # Two-key advisory locks are separate from the bigint locks used for document writes.
        conn.execute("SELECT pg_advisory_xact_lock(hashtext('retrieval.document_chunks'), 0)")
        if conn.execute(SCHEMA_READY_SQL).fetchone()[0]:
            return
        conn.execute("CREATE EXTENSION IF NOT EXISTS vector")
        conn.execute(SCHEMA_SQL)


def source_state(conn: psycopg.Connection, source_id: str) -> tuple[str | None, set[str]]:
    """Return (current content hash, strategies stored by the current chunker) for a source.

    The hash is None when nothing is stored, or when rows of more than one
    version exist (the caller then replaces them all). A strategy whose rows
    were written with an older CHUNKER_VERSION is left out, so it is re-indexed.
    """
    try:
        rows = conn.execute(
            "SELECT DISTINCT content_hash, split_strategy, chunker_version FROM document_chunks "
            "WHERE source_id = %s",
            (source_id,),
        ).fetchall()
    except psycopg.Error as exc:
        raise DatabaseError("Could not read the document's indexed state.") from exc
    if not rows:
        return None, set()
    hashes = {r[0] for r in rows}
    current = next(iter(hashes)) if len(hashes) == 1 else None
    return current, {r[1] for r in rows if r[2] == CHUNKER_VERSION}


@dataclass(frozen=True)
class WriteResult:
    """Outcome of ``write_document``: rows of older versions deleted, and whether chunks were written."""

    deleted: int
    written: bool


def write_document(
    conn: psycopg.Connection,
    *,
    source_id: str,
    filename: str,
    strategy: str,
    content_hash: str,
    rows: Sequence[ChunkRow],
    still_current: Callable[[], bool] | None = None,
) -> WriteResult:
    """Store one document's chunks in a single transaction.

    The transaction holds a lock on ``source_id``, so concurrent runs for the
    same document write one at a time, and the version rule is applied to what
    is stored at that moment rather than to what was read before embedding:
    rows of any other version (every strategy) are deleted, and if this version
    and strategy are already stored, by a run that finished in the meantime,
    nothing is written. Any failure rolls the whole transaction back, leaving
    the previous version intact.

    ``still_current`` is called once the lock is held. If it returns False,
    this version is no longer the document's current one (the file changed
    after it was read, and a newer run may already have stored the new
    version), so nothing is deleted or written and StaleVersionError is raised.
    """
    from pgvector import Vector

    try:
        with conn.transaction():
            conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (source_id,))
            if still_current is not None and not still_current():
                raise StaleVersionError(
                    f"{filename} changed while it was being indexed, so this run's version is out of "
                    "date and nothing was written. Run the command again to index the current file."
                )
            # Rows of any other version, and this strategy's rows from an older chunker.
            deleted = conn.execute(
                "DELETE FROM document_chunks WHERE source_id = %s AND (content_hash <> %s "
                "OR (split_strategy = %s AND chunker_version <> %s))",
                (source_id, content_hash, strategy, CHUNKER_VERSION),
            ).rowcount
            already = conn.execute(
                "SELECT 1 FROM document_chunks WHERE source_id = %s AND split_strategy = %s LIMIT 1",
                (source_id, strategy),
            ).fetchone()
            if already:
                return WriteResult(deleted, written=False)
            with conn.cursor() as cur:
                cur.executemany(
                    """
                    INSERT INTO document_chunks
                        (chunk_text, embedding, filename, source_id, split_strategy,
                         content_hash, chunk_index, page_number, chunker_version)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                    """,
                    [
                        (r.chunk_text, Vector(list(r.embedding)), filename, source_id, strategy,
                         content_hash, r.chunk_index, r.page_number, CHUNKER_VERSION)
                        for r in rows
                    ],
                )
        return WriteResult(deleted, written=True)
    except psycopg.Error as exc:
        detail = exc.diag.message_primary if getattr(exc, "diag", None) else None
        raise DatabaseError(
            f"Writing chunks failed and was rolled back; the previous version is unchanged"
            f"{': ' + detail if detail else ''}."
        ) from exc


def _filters(strategy: str | None, filename: str | None) -> tuple[str, list]:
    clauses, params = [], []
    if strategy:
        clauses.append("split_strategy = %s")
        params.append(strategy)
    if filename:
        clauses.append("filename = %s")
        params.append(filename)
    return (" WHERE " + " AND ".join(clauses)) if clauses else "", params


def count_chunks(conn: psycopg.Connection, strategy: str | None = None, filename: str | None = None) -> int:
    """Number of stored chunks, optionally limited to one strategy and/or file name."""
    where, params = _filters(strategy, filename)
    try:
        return conn.execute(f"SELECT count(*) FROM document_chunks{where}", params).fetchone()[0]
    except psycopg.Error as exc:
        raise DatabaseError("Could not query the document_chunks table.") from exc


def search(
    conn: psycopg.Connection,
    query_vector: Sequence[float],
    top_k: int,
    min_score: float | None = None,
    strategy: str | None = None,
    filename: str | None = None,
) -> list[SearchHit]:
    """Exact nearest-neighbour search by cosine distance.

    Returns at most ``top_k`` hits, best first. Hits below ``min_score`` are
    dropped, and so are near-duplicates (see ``drop_near_duplicates``), e.g. the
    same passage indexed with several strategies. Fewer than ``top_k`` hits are
    returned only when the matching rows hold fewer distinct passages: when
    duplicates crowd the candidate window, it is widened and the query rerun.
    """
    from pgvector import Vector

    where, params = _filters(strategy, filename)
    qv = Vector(list(query_vector))
    if min_score is not None:
        where += (" AND " if where else " WHERE ") + "1 - (embedding <=> %s) >= %s"
        params = [*params, qv, min_score]
    sql = f"""
        SELECT id, filename, source_id, split_strategy, chunk_index, page_number, chunk_text,
               1 - (embedding <=> %s) AS similarity
        FROM document_chunks{where}
        ORDER BY embedding <=> %s, id
        LIMIT %s
    """
    limit = top_k * CANDIDATE_FACTOR
    while True:
        try:
            rows = conn.execute(sql, [qv, *params, qv, limit]).fetchall()
        except psycopg.Error as exc:
            raise DatabaseError("Similarity search query failed.") from exc
        hits = drop_near_duplicates([SearchHit(*row) for row in rows])
        if len(hits) >= top_k or len(rows) < limit:  # enough, or every matching row seen
            return hits[:top_k]
        limit *= CANDIDATE_GROWTH


def drop_near_duplicates(hits: Sequence[SearchHit], threshold: float = DUPLICATE_OVERLAP) -> list[SearchHit]:
    """Keep hits in order, skipping any that repeats a better hit of the same source.

    The same passage appears more than once when a document is indexed with
    several strategies: the paragraph chunk and the fixed window over the same
    text would otherwise both be returned. Hits from different strategies are
    duplicates when at least ``threshold`` of the shorter one's distinct words
    also appear in the other.

    Chunks of one strategy are separate passages by construction, so they are
    duplicates only when their text is identical. Similar passages with
    different answers, such as two rows of a refund table, are both kept, and
    so are consecutive fixed windows, which share only their 20-word overlap.
    """
    kept: list[tuple[SearchHit, set[str]]] = []
    for hit in hits:
        words = set(hit.chunk_text.lower().split())
        if not any(
            other.source_id == hit.source_id and _is_duplicate(hit, words, other, other_words, threshold)
            for other, other_words in kept
        ):
            kept.append((hit, words))
    return [hit for hit, _ in kept]


def _is_duplicate(hit: SearchHit, words: set[str], other: SearchHit, other_words: set[str],
                  threshold: float) -> bool:
    if hit.split_strategy == other.split_strategy:
        return hit.chunk_text.split() == other.chunk_text.split()
    return _overlap(words, other_words) >= threshold


def _overlap(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / min(len(a), len(b))
