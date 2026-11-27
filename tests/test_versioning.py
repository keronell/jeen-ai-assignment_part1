"""Integration tests for source identity, the version rule, and rollback.

Run against the Compose PostgreSQL (test database), with Gemini faked.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier

import pytest
from psycopg.conninfo import make_conninfo

import index_documents
import search
from conftest import INVOICE_TEXT, PASSWORD_TEXT, make_docx, rows
from index_documents import compute_source_id


def index(path: Path, strategy: str, root: Path) -> int:
    return index_documents.main(["--file", str(path), "--strategy", strategy, "--source-root", str(root)])


def test_index_writes_required_columns(tmp_path, db, fake_embedder):
    path = make_docx(tmp_path / "guide.docx", [PASSWORD_TEXT, INVOICE_TEXT])
    assert index(path, "paragraph", tmp_path) == 0
    result = rows(db, "SELECT id, chunk_text, vector_dims(embedding), filename, split_strategy, created_at, "
                      "source_id, chunk_index FROM document_chunks ORDER BY chunk_index")
    assert [(r[1], r[2], r[3], r[4], r[6], r[7]) for r in result] == [
        (PASSWORD_TEXT, 768, "guide.docx", "paragraph", "guide.docx", 0),
        (INVOICE_TEXT, 768, "guide.docx", "paragraph", "guide.docx", 1),
    ]
    assert all(r[0] is not None and r[5] is not None for r in result)


def test_unchanged_rerun_makes_no_embedding_calls(tmp_path, db, fake_embedder, capsys):
    path = make_docx(tmp_path / "guide.docx", [PASSWORD_TEXT, INVOICE_TEXT])
    assert index(path, "paragraph", tmp_path) == 0
    before = rows(db)
    calls = fake_embedder.total_calls
    assert index(path, "paragraph", tmp_path) == 0
    assert "Already indexed" in capsys.readouterr().out
    assert fake_embedder.total_calls == calls
    assert rows(db) == before


def test_same_basename_in_different_folders_are_independent(tmp_path, db, fake_embedder):
    a = make_docx(tmp_path / "customer-a" / "guide.docx", [PASSWORD_TEXT])
    b = make_docx(tmp_path / "customer-b" / "guide.docx", [INVOICE_TEXT])
    assert index(a, "paragraph", tmp_path) == 0
    assert index(b, "paragraph", tmp_path) == 0
    b_rows = rows(db, "SELECT chunk_text, content_hash FROM document_chunks WHERE source_id = 'customer-b/guide.docx'")

    make_docx(a, [PASSWORD_TEXT, "A new paragraph about two-factor authentication codes and recovery."])
    assert index(a, "paragraph", tmp_path) == 0

    assert rows(db, "SELECT chunk_text, content_hash FROM document_chunks WHERE source_id = 'customer-b/guide.docx'") == b_rows
    assert len(rows(db, "SELECT 1 FROM document_chunks WHERE source_id = 'customer-a/guide.docx'")) == 2


def test_new_version_removes_old_version_for_all_strategies(tmp_path, db, fake_embedder, capsys):
    path = make_docx(tmp_path / "guide.docx", [PASSWORD_TEXT, INVOICE_TEXT])
    assert index(path, "fixed", tmp_path) == 0
    assert index(path, "paragraph", tmp_path) == 0
    v1_hash = rows(db, "SELECT DISTINCT content_hash FROM document_chunks")[0][0]

    make_docx(path, [PASSWORD_TEXT, "Invoices now live under Settings, then Billing, then History."])
    assert index(path, "paragraph", tmp_path) == 0
    assert "Replaced 3 chunk(s)" in capsys.readouterr().out  # 1 fixed + 2 paragraph

    remaining = rows(db)
    assert {r[1] for r in remaining} == {"paragraph"}  # fixed must be re-indexed for v2
    assert v1_hash not in {r[2] for r in remaining}


def test_new_strategy_for_same_version_coexists(tmp_path, db, fake_embedder):
    path = make_docx(tmp_path / "guide.docx", [PASSWORD_TEXT, INVOICE_TEXT])
    assert index(path, "paragraph", tmp_path) == 0
    assert index(path, "sentence", tmp_path) == 0
    assert {r[1] for r in rows(db)} == {"paragraph", "sentence"}


def index_during_embedding(fake_embedder, action):
    """Run ``action`` while the next indexing run is embedding, after it read the stored state."""
    embed = fake_embedder.embed_documents

    def embed_then_act(texts, progress=None):
        fake_embedder.embed_documents = embed
        action()
        return embed(texts, progress)

    fake_embedder.embed_documents = embed_then_act


def test_concurrent_runs_for_a_new_version_keep_both_strategies(tmp_path, db, fake_embedder, capsys):
    path = make_docx(tmp_path / "guide.docx", [PASSWORD_TEXT, INVOICE_TEXT])
    assert index(path, "fixed", tmp_path) == 0
    assert index(path, "paragraph", tmp_path) == 0
    make_docx(path, [PASSWORD_TEXT, "Invoices now live under Settings, then Billing, then History."])

    # Both runs see the old version before either writes the new one.
    index_during_embedding(fake_embedder, lambda: index(path, "fixed", tmp_path))
    assert index(path, "paragraph", tmp_path) == 0

    remaining = rows(db)
    assert {r[1] for r in remaining} == {"fixed", "paragraph"}
    assert len({r[2] for r in remaining}) == 1  # only the new version


def test_concurrent_runs_for_the_same_strategy_write_once(tmp_path, db, fake_embedder, capsys):
    path = make_docx(tmp_path / "guide.docx", [PASSWORD_TEXT, INVOICE_TEXT])
    index_during_embedding(fake_embedder, lambda: index(path, "paragraph", tmp_path))
    assert index(path, "paragraph", tmp_path) == 0
    assert "Already indexed by another run" in capsys.readouterr().out
    assert [r[3] for r in rows(db)] == [0, 1]


def test_run_that_read_an_older_version_does_not_replace_a_newer_one(tmp_path, db, fake_embedder, capsys):
    path = make_docx(tmp_path / "guide.docx", [PASSWORD_TEXT, INVOICE_TEXT])

    def update_and_index_v2():
        make_docx(path, [PASSWORD_TEXT, "Invoices now live under Settings, then Billing, then History."])
        assert index(path, "paragraph", tmp_path) == 0

    # The v1 run is still embedding when v2 is written and indexed.
    index_during_embedding(fake_embedder, update_and_index_v2)
    assert index(path, "paragraph", tmp_path) == 4
    assert "changed while it was being indexed" in capsys.readouterr().err

    remaining = rows(db, "SELECT chunk_text FROM document_chunks ORDER BY chunk_index")
    assert [r[0] for r in remaining] == [PASSWORD_TEXT, "Invoices now live under Settings, then Billing, then History."]


def test_rows_from_an_older_chunker_are_reindexed(tmp_path, db, fake_embedder, capsys):
    from retrieval.config import CHUNKER_VERSION

    path = make_docx(tmp_path / "guide.docx", [PASSWORD_TEXT, INVOICE_TEXT])
    assert index(path, "paragraph", tmp_path) == 0
    assert index(path, "fixed", tmp_path) == 0
    rows(db, "UPDATE document_chunks SET chunker_version = 1 RETURNING 1")  # as if written before
    calls = fake_embedder.total_calls

    assert index(path, "paragraph", tmp_path) == 0
    out = capsys.readouterr().out
    assert "Already indexed" not in out and "Replaced 2 chunk(s)" in out
    assert fake_embedder.total_calls == calls + 1
    versions = rows(db, "SELECT split_strategy, chunker_version, count(*) FROM document_chunks "
                        "GROUP BY 1, 2 ORDER BY 1")
    assert versions == [("fixed", 1, 1), ("paragraph", CHUNKER_VERSION, 2)]  # fixed waits for its own run

    assert index(path, "paragraph", tmp_path) == 0
    assert "Already indexed" in capsys.readouterr().out


def test_table_from_before_chunker_version_is_migrated(db):
    import psycopg

    from retrieval.db import connect

    with psycopg.connect(db, autocommit=True) as conn:
        conn.execute("ALTER TABLE document_chunks DROP COLUMN chunker_version")
    with connect(db):
        pass
    assert rows(db, "SELECT column_default, is_nullable FROM information_schema.columns "
                    "WHERE table_name = 'document_chunks' AND column_name = 'chunker_version'") == [("1", "NO")]


def test_simultaneous_first_connections_initialize_one_schema(fresh_test_db):
    from retrieval.db import connect, count_chunks

    clients = 4
    ready = Barrier(clients, timeout=10)
    url = make_conninfo(fresh_test_db, options="-c lock_timeout=10000 -c default_transaction_isolation=serializable")

    def first_connection():
        ready.wait()
        with connect(url) as conn:
            with conn.transaction():
                assert conn.execute("SHOW transaction_isolation").fetchone() == ("serializable",)
                return count_chunks(conn)

    with ThreadPoolExecutor(max_workers=clients) as pool:
        calls = [pool.submit(first_connection) for _ in range(clients)]
        assert [call.result() for call in calls] == [0] * clients


@pytest.mark.parametrize("open_transaction", [
    "SELECT count(*) FROM document_chunks",  # a search or a version check in progress
    "INSERT INTO document_chunks (chunk_text, embedding, filename, source_id, split_strategy, "
    "content_hash, chunk_index) VALUES ('t', array_fill(0, ARRAY[768])::vector, 'f', 's', "
    "'fixed', 'h', 0)",  # another document being written
])
def test_connecting_does_not_wait_for_other_transactions(db, monkeypatch, open_transaction):
    import psycopg

    from retrieval.db import connect

    with connect(db):  # the schema and its migration already exist
        pass
    monkeypatch.setenv("PGOPTIONS", "-c lock_timeout=2000")  # fail instead of hanging
    with psycopg.connect(db) as other:
        other.execute(open_transaction)  # left open: psycopg starts a transaction
        with connect(db) as conn:
            assert conn.execute("SELECT 1").fetchone() == (1,)
        other.rollback()


def test_failed_replacement_keeps_previous_version_searchable(tmp_path, db, fake_embedder, capsys):
    path = make_docx(tmp_path / "guide.docx", [PASSWORD_TEXT, INVOICE_TEXT])
    assert index(path, "paragraph", tmp_path) == 0
    before = rows(db, "SELECT chunk_text, content_hash, chunk_index FROM document_chunks ORDER BY chunk_index")

    # v2 gets vectors of the wrong size, so PostgreSQL rejects the INSERT that
    # runs after the DELETE of v1, inside the same transaction.
    make_docx(path, [PASSWORD_TEXT, "Completely rewritten billing section."])
    fake_embedder.dim = 767
    assert index(path, "paragraph", tmp_path) == 7
    err = capsys.readouterr().err
    assert "rolled back" in err and "previous version is unchanged" in err

    assert rows(db, "SELECT chunk_text, content_hash, chunk_index FROM document_chunks ORDER BY chunk_index") == before
    fake_embedder.dim = 768
    assert search.main(["--query", PASSWORD_TEXT, "--top-k", "1"]) == 0
    assert PASSWORD_TEXT[:40] in capsys.readouterr().out


def test_source_id_is_independent_of_working_directory(tmp_path, monkeypatch):
    root = tmp_path / "repo"
    doc = root / "docs" / "guide.pdf"
    doc.parent.mkdir(parents=True)
    doc.write_bytes(b"%PDF")
    monkeypatch.chdir(root)
    from_root = compute_source_id(Path("docs/guide.pdf"), root)
    monkeypatch.chdir(root / "docs")
    from_docs = compute_source_id(Path("guide.pdf"), root)
    assert from_root == from_docs == "docs/guide.pdf"


def test_source_id_outside_root_is_absolute_posix(tmp_path):
    outside = tmp_path / "elsewhere" / "guide.pdf"
    outside.parent.mkdir()
    outside.write_bytes(b"%PDF")
    sid = compute_source_id(outside, tmp_path / "repo")
    assert sid == outside.resolve().as_posix() and "\\" not in sid


def test_no_transaction_is_held_open_while_embedding(tmp_path, db, fake_embedder, monkeypatch):
    # Hosted PostgreSQL often kills sessions that sit "idle in transaction";
    # indexing must not hold one open during the (slow) Gemini call.
    seen = []
    original = fake_embedder.embed_documents

    def embed_and_inspect(texts, progress=None):
        seen.extend(rows(db, "SELECT state FROM pg_stat_activity WHERE datname = current_database() "
                             "AND pid <> pg_backend_pid()"))
        return original(texts, progress)

    monkeypatch.setattr(fake_embedder, "embed_documents", embed_and_inspect)
    path = make_docx(tmp_path / "guide.docx", [PASSWORD_TEXT])
    assert index(path, "paragraph", tmp_path) == 0
    assert seen, "the indexing connection should be visible"
    assert ("idle in transaction",) not in seen


def test_progress_is_printed_only_for_multi_batch_documents(tmp_path, db, fake_embedder, capsys):
    sentence = "This paragraph is long enough to be its own chunk number {}."
    small = make_docx(tmp_path / "small.docx", [sentence.format(i) for i in range(3)])
    assert index(small, "paragraph", tmp_path) == 0
    assert "Embedded" not in capsys.readouterr().out

    large = make_docx(tmp_path / "large.docx", [sentence.format(i) for i in range(101)])
    assert index(large, "paragraph", tmp_path) == 0
    assert "Embedded 101/101 chunk(s)..." in capsys.readouterr().out
