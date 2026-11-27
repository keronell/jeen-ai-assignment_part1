"""Shared CLI error handling: unexpected errors, Ctrl+C, and secret redaction."""

from __future__ import annotations

import psycopg
import pytest

import index_documents
import search
from conftest import PASSWORD_TEXT, make_docx
from retrieval.cli import redact, run_cli
from retrieval.db import source_state
from retrieval.errors import DatabaseError, EmbeddingError, NoTextError

KEY = "AIzaTESTKEY-0123456789"
URL = "postgresql://jeen:s3cret-pw@127.0.0.1:1/jeen_rag"


@pytest.fixture
def secrets(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", KEY)
    monkeypatch.setenv("POSTGRES_URL", URL)


def boom(exc):
    def action(*_args, **_kwargs):
        raise exc
    return action


def test_app_error_keeps_its_exit_code(capsys):
    assert run_cli(boom(NoTextError("No extractable text found in x.pdf."))) == 5
    assert capsys.readouterr().err == "Error: No extractable text found in x.pdf.\n"


def test_unexpected_error_is_one_line_with_exit_1(secrets, capsys):
    assert run_cli(boom(RuntimeError("something broke"))) == 1
    err = capsys.readouterr().err
    assert err == "Unexpected error (RuntimeError): something broke\n"
    assert "Traceback" not in err


def test_unexpected_error_message_never_shows_secrets(secrets, capsys):
    assert run_cli(boom(RuntimeError(f"key={KEY} url={URL} pw=s3cret-pw"))) == 1
    err = capsys.readouterr().err
    assert KEY not in err and "s3cret-pw" not in err and URL not in err
    assert err == "Unexpected error (RuntimeError): key=*** url=*** pw=***\n"


@pytest.mark.parametrize("error", [
    EmbeddingError(f"Gemini rejected the embedding request: API key {KEY} has expired."),
    DatabaseError("Writing chunks failed and was rolled back: password s3cret-pw rejected."),
])
def test_handled_error_message_never_shows_secrets(secrets, capsys, error):
    assert run_cli(boom(error)) == error.exit_code
    err = capsys.readouterr().err
    assert KEY not in err and "s3cret-pw" not in err
    assert err.startswith("Error: ") and "***" in err


def test_keyboard_interrupt_exits_130(capsys):
    assert run_cli(boom(KeyboardInterrupt())) == 130
    assert capsys.readouterr().err == "Interrupted.\n"


def test_redact_ignores_unset_values(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "")
    monkeypatch.setenv("POSTGRES_URL", "")
    assert redact("nothing to hide") == "nothing to hide"


def test_short_secret_is_removed_where_it_stands_alone(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "")
    monkeypatch.setenv("POSTGRES_URL", "postgresql://jeen:abc@127.0.0.1:1/jeen_rag")
    assert redact('password "abc" rejected; pw=abc.') == 'password "***" rejected; pw=***.'
    assert redact("abcdef xabc abc1") == "abcdef xabc abc1"  # inside longer words it stays


def test_handled_error_with_a_short_password_never_shows_it(monkeypatch, capsys):
    monkeypatch.setenv("POSTGRES_URL", "postgresql://jeen:abc@127.0.0.1:1/jeen_rag")
    assert run_cli(boom(DatabaseError('password authentication failed: "abc"'))) == 7
    assert capsys.readouterr().err == 'Error: password authentication failed: "***"\n'


def test_index_cli_reports_unexpected_extraction_error(tmp_path, env, monkeypatch, capsys):
    path = make_docx(tmp_path / "ok.docx", [PASSWORD_TEXT])

    def broken(_path):
        raise IndexError("list index out of range")

    monkeypatch.setattr(index_documents, "extract_blocks", broken)
    assert index_documents.main(["--file", str(path), "--strategy", "paragraph"]) == 1
    assert capsys.readouterr().err == "Unexpected error (IndexError): list index out of range\n"


def test_search_cli_reports_ctrl_c(env, monkeypatch, capsys):
    monkeypatch.setattr(search, "connect", boom(KeyboardInterrupt()))
    assert search.main(["--query", "login issue"]) == 130
    assert capsys.readouterr().err == "Interrupted.\n"


def test_source_state_query_failure_is_a_database_error():
    class BrokenConn:
        def execute(self, *args):
            raise psycopg.OperationalError("server closed the connection unexpectedly")

    with pytest.raises(DatabaseError, match="indexed state"):
        source_state(BrokenConn(), "docs/a.pdf")


def test_output_is_utf8_even_when_the_stream_is_cp1252(monkeypatch):
    import io
    import sys

    from retrieval.cli import use_utf8_output

    buffer = io.BytesIO()
    stream = io.TextIOWrapper(buffer, encoding="cp1252")  # Windows redirected output before 3.15
    monkeypatch.setattr(sys, "stdout", stream)
    use_utf8_output()
    print("שלום “quotes”")
    stream.flush()
    assert buffer.getvalue().decode("utf-8").rstrip("\r\n") == "שלום “quotes”"
