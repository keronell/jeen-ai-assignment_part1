"""Error handling in index_documents.py: every failure gives a clear message and exit code.

These tests never reach Gemini or the real database.
"""

from __future__ import annotations

import pytest

import index_documents
from conftest import PASSWORD_TEXT, make_docx, make_image_only_pdf, make_pdf
from retrieval import config
from retrieval.errors import EmbeddingError


def run_index(path, strategy="paragraph", *extra):
    return index_documents.main(["--file", str(path), "--strategy", strategy, *extra])


def test_missing_file(tmp_path, env, capsys):
    assert run_index(tmp_path / "nope.pdf") == 4
    assert "File not found: nope.pdf" in capsys.readouterr().err


def test_directory_instead_of_file(tmp_path, env, capsys):
    folder = tmp_path / "folder.pdf"
    folder.mkdir()
    assert run_index(folder) == 4
    assert "Not a file" in capsys.readouterr().err


@pytest.mark.parametrize("name", ["notes.txt", "slides.pptx", "noextension"])
def test_unsupported_file_type(tmp_path, env, capsys, name):
    path = tmp_path / name
    path.write_text("some text")
    assert run_index(path) == 4
    assert "Unsupported file type" in capsys.readouterr().err


def test_extension_check_is_case_insensitive(tmp_path, env, fake_embedder, capsys):
    path = make_docx(tmp_path / "UPPER.DOCX", [PASSWORD_TEXT])
    # Passes validation and extraction, then fails at the (dummy) database.
    assert run_index(path) == 7


def test_corrupt_pdf_truncated(tmp_path, env, capsys):
    good = make_pdf(tmp_path / "good.pdf", [PASSWORD_TEXT])
    bad = tmp_path / "truncated.pdf"
    bad.write_bytes(good.read_bytes()[:400])
    assert run_index(bad) == 4
    captured = capsys.readouterr()
    assert "appears to be corrupt" in captured.err
    assert "EOF marker" not in captured.err  # pypdf's own warning is silenced


def test_corrupt_pdf_garbage(tmp_path, env, capsys):
    bad = tmp_path / "garbage.pdf"
    bad.write_bytes(b"%PDF-1.4\nthis is not really a pdf")
    assert run_index(bad) == 4
    assert "appears to be corrupt" in capsys.readouterr().err


def test_corrupt_docx(tmp_path, env, capsys):
    bad = tmp_path / "fake.docx"
    bad.write_text("plain text renamed to docx")
    assert run_index(bad) == 4
    assert "appears to be corrupt" in capsys.readouterr().err


def test_image_only_pdf_has_no_text(tmp_path, env, capsys):
    path = make_image_only_pdf(tmp_path / "scan.pdf")
    assert run_index(path) == 5
    err = capsys.readouterr().err
    assert "No extractable text" in err and "scanned" in err


def test_empty_docx_has_no_text(tmp_path, env, capsys):
    path = make_docx(tmp_path / "empty.docx", [])
    assert run_index(path) == 5
    assert "No extractable text found in empty.docx" in capsys.readouterr().err


def test_whitespace_only_docx_has_no_text(tmp_path, env, capsys):
    path = make_docx(tmp_path / "blank.docx", ["   ", "\t", ""])
    assert run_index(path) == 5


def test_missing_settings(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(config, "load_dotenv", lambda *a, **k: None)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("POSTGRES_URL", raising=False)
    path = make_docx(tmp_path / "doc.docx", [PASSWORD_TEXT])
    assert run_index(path) == 3
    err = capsys.readouterr().err
    assert "GEMINI_API_KEY" in err and "POSTGRES_URL" in err


def test_database_unreachable_fails_before_gemini(tmp_path, monkeypatch, fake_embedder, capsys):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key-not-real")
    monkeypatch.setenv("POSTGRES_URL", "postgresql://someone:s3cret-pw@127.0.0.1:1/somedb")
    path = make_docx(tmp_path / "doc.docx", [PASSWORD_TEXT])
    assert run_index(path) == 7
    captured = capsys.readouterr()
    # Refused connections surface as "Could not connect" or (on Windows) "Timed out".
    assert "connecting to PostgreSQL" in captured.err or "connect to PostgreSQL" in captured.err
    assert "docker compose up -d" in captured.err
    assert "s3cret-pw" not in captured.out + captured.err
    assert "127.0.0.1:1" not in captured.out + captured.err
    assert fake_embedder.total_calls == 0


def test_malformed_postgres_url_is_not_echoed(tmp_path, monkeypatch, fake_embedder, capsys):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key-not-real")
    monkeypatch.setenv("POSTGRES_URL", "not a url with s3cret-pw")
    path = make_docx(tmp_path / "doc.docx", [PASSWORD_TEXT])
    assert run_index(path) == 7
    captured = capsys.readouterr()
    assert "s3cret-pw" not in captured.out + captured.err


def test_embedding_failure_writes_nothing(tmp_path, db, fake_embedder, capsys):
    from conftest import rows

    fake_embedder.fail_with = EmbeddingError("Gemini rejected the API key (check GEMINI_API_KEY in .env).")
    path = make_docx(tmp_path / "doc.docx", [PASSWORD_TEXT])
    assert run_index(path, "paragraph", "--source-root", str(tmp_path)) == 6
    assert "Gemini rejected the API key" in capsys.readouterr().err
    assert rows(db) == []


def test_invalid_strategy_is_rejected_by_argparse(tmp_path, env):
    with pytest.raises(SystemExit) as exc:
        run_index(tmp_path / "x.pdf", "words")
    assert exc.value.code == 2


def test_pdf_that_fails_while_reading_a_page_is_corrupt(tmp_path, env, capsys, monkeypatch):
    # The file opens, then the parser fails deep inside the page tree.
    from pypdf import PageObject

    def broken(self, *args, **kwargs):
        raise IndexError("list index out of range")

    monkeypatch.setattr(PageObject, "extract_text", broken)
    path = make_pdf(tmp_path / "broken_page.pdf", [PASSWORD_TEXT])
    assert run_index(path) == 4
    err = capsys.readouterr().err
    assert "broken_page.pdf: the PDF appears to be corrupt" in err
    assert "Unexpected error" not in err


def test_docx_that_fails_while_reading_the_body_is_corrupt(tmp_path, env, capsys, monkeypatch):
    # The package opens, then walking the body content fails.
    from docx.document import Document

    def broken(self):
        raise IndexError("list index out of range")

    monkeypatch.setattr(Document, "iter_inner_content", broken)
    path = make_docx(tmp_path / "broken_body.docx", [PASSWORD_TEXT])
    assert run_index(path) == 4
    err = capsys.readouterr().err
    assert "broken_body.docx: the DOCX appears to be corrupt" in err
    assert "Unexpected error" not in err
