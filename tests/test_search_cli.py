"""search.py: argument validation and the three empty-result paths."""

from __future__ import annotations

import pytest

import index_documents
import search
from conftest import INVOICE_TEXT, PASSWORD_TEXT, make_docx


def run_search(*args) -> int:
    return search.main(["--query", *args])


@pytest.mark.parametrize("argv", [["--query", "   "], ["--query", "x", "--top-k", "0"],
                                  ["--query", "x", "--top-k", "-3"], ["--query", "x", "--top-k", "two"],
                                  ["--query", "x", "--strategy", "words"],
                                  ["--query", "x", "--min-score", "nan"], ["--query", "x", "--min-score", "inf"],
                                  ["--query", "x", "--min-score", "1.5"], ["--query", "x", "--min-score", "-2"],
                                  ["--query", "x", "--min-score", "high"]])
def test_invalid_arguments_exit_2(argv, env):
    with pytest.raises(SystemExit) as exc:
        search.main(argv)
    assert exc.value.code == 2


def test_empty_table_gives_indexing_guidance_without_gemini(db, fake_embedder, capsys):
    assert run_search("login issue") == 0
    assert "No documents are indexed yet" in capsys.readouterr().out
    assert fake_embedder.total_calls == 0


@pytest.fixture
def indexed(tmp_path, db, fake_embedder):
    path = make_docx(tmp_path / "guide.docx", [PASSWORD_TEXT, INVOICE_TEXT])
    assert index_documents.main(["--file", str(path), "--strategy", "paragraph", "--source-root", str(tmp_path)]) == 0
    return fake_embedder


def test_filters_matching_nothing(indexed, capsys):
    calls = indexed.total_calls
    assert run_search("login issue", "--filename", "does-not-exist.pdf") == 0
    assert "No indexed chunks match the given filters" in capsys.readouterr().out
    assert run_search("login issue", "--strategy", "fixed") == 0
    assert "No indexed chunks match the given filters" in capsys.readouterr().out
    assert indexed.total_calls == calls


def test_min_score_above_every_result(indexed, capsys):
    assert run_search("login issue", "--min-score", "0.99") == 0
    assert "No relevant passages found for this query (min score 0.99)" in capsys.readouterr().out


def test_results_are_ranked_and_limited(indexed, capsys):
    # The fake embedder maps identical text to identical vectors (similarity 1.0).
    assert run_search(INVOICE_TEXT, "--top-k", "1") == 0
    out = capsys.readouterr().out
    assert "Top 1 result(s)" in out and "similarity 1.0000" in out and "chunk=1" in out
    assert indexed.query_calls == [INVOICE_TEXT]


def test_filters_restrict_results(indexed, capsys):
    assert run_search(PASSWORD_TEXT, "--filename", "guide.docx", "--strategy", "paragraph", "--top-k", "5") == 0
    out = capsys.readouterr().out
    assert "Top 2 result(s)" in out and "strategy=paragraph" in out


def test_database_down(monkeypatch, fake_embedder, capsys):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key-not-real")
    monkeypatch.setenv("POSTGRES_URL", "postgresql://someone:s3cret-pw@127.0.0.1:1/somedb")
    assert run_search("login issue") == 7
    captured = capsys.readouterr()
    assert "s3cret-pw" not in captured.out + captured.err
    assert fake_embedder.total_calls == 0


def test_same_passage_from_several_strategies_is_shown_once(tmp_path, db, fake_embedder, capsys):
    path = make_docx(tmp_path / "guide.docx", [PASSWORD_TEXT, INVOICE_TEXT])
    for strategy in ("paragraph", "sentence", "fixed"):
        assert index_documents.main(["--file", str(path), "--strategy", strategy,
                                     "--source-root", str(tmp_path)]) == 0
    capsys.readouterr()
    assert run_search(PASSWORD_TEXT, "--top-k", "5") == 0
    out = capsys.readouterr().out
    # The sentence and fixed chunks each contain both paragraphs, so they repeat
    # the paragraph hits and are dropped: 2 results instead of 4.
    assert "Top 2 result(s)" in out
    assert "similarity 1.0000" in out and "strategy=paragraph  chunk=0" in out
    assert "strategy=fixed" not in out and "strategy=sentence" not in out


@pytest.mark.parametrize("value", ["-1", "0", "0.6", "1"])
def test_min_score_accepts_the_similarity_range(value):
    assert search.parse_args(["--query", "x", "--min-score", value]).min_score == float(value)
