"""Shared fixtures: generated documents, a fake embedder, and a test database.

Integration tests use a separate database (``jeen_rag_test`` on the server in
POSTGRES_URL, or TEST_POSTGRES_URL if set) and are skipped when it is not
reachable. Each test empties it, so the session stops if it is the
application's database. Gemini is never called from the test suite.
"""

from __future__ import annotations

import getpass
import hashlib
import os
import random
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest
from dotenv import dotenv_values
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo

import index_documents
import search
from retrieval.config import EMBEDDING_DIM, PROJECT_ROOT

TEST_DB_NAME = "jeen_rag_test"


# --- documents -----------------------------------------------------------

def make_docx(path: Path, paragraphs: list[str]) -> Path:
    import docx

    path.parent.mkdir(parents=True, exist_ok=True)
    document = docx.Document()
    for text in paragraphs:
        document.add_paragraph(text)
    document.save(str(path))
    return path


def make_pdf(path: Path, paragraphs: list[str]) -> Path:
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

    path.parent.mkdir(parents=True, exist_ok=True)
    styles = getSampleStyleSheet()
    story = []
    for text in paragraphs:
        story += [Paragraph(text, styles["BodyText"]), Spacer(1, 8)]
    SimpleDocTemplate(str(path), pagesize=A4).build(story)
    return path


def make_image_only_pdf(path: Path) -> Path:
    """A PDF with drawings but no text layer, like a scanned page."""
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    path.parent.mkdir(parents=True, exist_ok=True)
    c = canvas.Canvas(str(path), pagesize=A4)
    c.rect(100, 500, 300, 200, fill=1)
    c.circle(250, 300, 80)
    c.showPage()
    c.save()
    return path


PASSWORD_TEXT = ("If you cannot sign in because you forgot your password, use the Forgot "
                 "password link on the sign-in page to receive a reset email.")
INVOICE_TEXT = ("Every invoice is stored in the Billing section of the dashboard, and each "
                "statement can be downloaded as a PDF for your accounting team.")


# --- fake embedder -------------------------------------------------------

def fake_vector(text: str, dim: int = EMBEDDING_DIM) -> list[float]:
    rng = random.Random(hashlib.sha256(text.encode()).digest())
    return [rng.uniform(-1, 1) for _ in range(dim)]


class FakeEmbedder:
    """Stands in for retrieval.embeddings.Embedder and records every call."""

    def __init__(self):
        self.document_calls: list[list[str]] = []
        self.query_calls: list[str] = []
        self.dim = EMBEDDING_DIM
        self.fail_with: Exception | None = None

    def __call__(self, api_key):  # used as the Embedder class: Embedder(api_key)
        return self

    def embed_documents(self, texts, progress=None):
        if self.fail_with:
            raise self.fail_with
        self.document_calls.append(list(texts))
        if progress:
            progress(len(texts), len(texts))
        return [fake_vector(t, self.dim) for t in texts]

    def embed_query(self, text):
        if self.fail_with:
            raise self.fail_with
        self.query_calls.append(text)
        return fake_vector(text, self.dim)

    @property
    def total_calls(self) -> int:
        return len(self.document_calls) + len(self.query_calls)


@pytest.fixture
def fake_embedder(monkeypatch) -> FakeEmbedder:
    fake = FakeEmbedder()
    monkeypatch.setattr(index_documents, "Embedder", fake)
    monkeypatch.setattr(search, "Embedder", fake)
    return fake


# --- environment and database --------------------------------------------

def _app_db_url() -> str | None:
    return os.getenv("POSTGRES_URL") or dotenv_values(PROJECT_ROOT / ".env").get("POSTGRES_URL")


def _test_db_url() -> str | None:
    if os.getenv("TEST_POSTGRES_URL"):
        return os.environ["TEST_POSTGRES_URL"]
    base = _app_db_url()
    if not base:
        return None
    params = conninfo_to_dict(base)
    params["dbname"] = TEST_DB_NAME
    return make_conninfo(**params)


@pytest.fixture
def env(monkeypatch):
    """Dummy settings so no test can reach the real database or Gemini by accident."""
    monkeypatch.setenv("GEMINI_API_KEY", "test-key-not-real")
    monkeypatch.setenv("POSTGRES_URL", "postgresql://nobody:pw@127.0.0.1:1/none")


def resolved_dbname(url: str) -> str:
    """The database a connection string reaches, filling gaps the way libpq does.

    A URL without a database name uses PGDATABASE, then the user name (from the
    URL, PGUSER, or the operating-system user).
    """
    params = conninfo_to_dict(url)
    return (params.get("dbname") or os.getenv("PGDATABASE") or params.get("user")
            or os.getenv("PGUSER") or getpass.getuser())


def _connected_dbname(url: str) -> str | None:
    """Name of the database a connection to ``url`` really opens, or None if it cannot connect."""
    try:
        with psycopg.connect(url, connect_timeout=3) as conn:
            return conn.execute("SELECT current_database()").fetchone()[0]
    except psycopg.OperationalError:
        return None


def is_app_database(test_url: str, app_url: str | None) -> bool:
    """True when the test connection would open the application's database.

    The databases both connections really open are compared, so defaults that
    libpq fills in (PGDATABASE, the user name) are accounted for. When the
    application database cannot be reached, the names libpq would use are
    compared instead. Only names are compared, because one server can be reached
    under several host names (localhost, 127.0.0.1, a container name).
    """
    if not app_url:
        return False
    app_db = _connected_dbname(app_url) or resolved_dbname(app_url)
    test_db = _connected_dbname(test_url) or resolved_dbname(test_url)
    return test_db == app_db


def create_test_database(url: str, app_url: str | None) -> bool:
    """Return True only if this call created the database.

    It is not created when it would be the application's database (an app URL
    is configured and names it); the guard in ``test_db_url`` then stops the
    session. Raises psycopg.OperationalError when the server is unreachable.
    """
    name = resolved_dbname(url)
    admin = make_conninfo(**{**conninfo_to_dict(url), "dbname": "postgres"})
    with psycopg.connect(admin, autocommit=True, connect_timeout=3) as conn:
        exists = conn.execute("SELECT 1 FROM pg_database WHERE datname = %s", (name,)).fetchone()
        if not exists and (not app_url or name != resolved_dbname(app_url)):
            conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
            return True
    return False


@pytest.fixture(scope="session")
def test_db_url() -> str:
    url = _test_db_url()
    if not url:
        pytest.skip("POSTGRES_URL is not configured")
    try:
        create_test_database(url, _app_db_url())
    except psycopg.OperationalError:
        pytest.skip("PostgreSQL is not reachable; start it with `docker compose up -d`")
    if is_app_database(url, _app_db_url()):
        pytest.exit("The test database is the application database from POSTGRES_URL; the tests "
                    "empty their database, so point TEST_POSTGRES_URL at a separate one.", returncode=4)
    return url


@pytest.fixture
def unused_db_url(test_db_url):
    return make_conninfo(test_db_url, dbname=f"jeen_test_{uuid4().hex}")


@pytest.fixture
def fresh_test_db(unused_db_url):
    """Create a database with only a test URL and clean up only if we created it."""
    if not create_test_database(unused_db_url, None):
        pytest.fail("Expected a fresh database name")
    try:
        yield unused_db_url
    finally:
        name = resolved_dbname(unused_db_url)
        with psycopg.connect(make_conninfo(unused_db_url, dbname="postgres"), autocommit=True) as conn:
            conn.execute(sql.SQL("DROP DATABASE {}").format(sql.Identifier(name)))


@pytest.fixture
def db(test_db_url, monkeypatch, env):
    """Point the CLIs at an empty test database."""
    monkeypatch.setenv("POSTGRES_URL", test_db_url)
    from retrieval.db import connect

    with connect(test_db_url) as conn:
        conn.execute("TRUNCATE document_chunks")
        conn.commit()
    yield test_db_url


def rows(url: str, sql: str = "SELECT source_id, split_strategy, content_hash, chunk_index FROM document_chunks ORDER BY 1, 2, 4", params=()):
    with psycopg.connect(url) as conn:
        return conn.execute(sql, params).fetchall()
