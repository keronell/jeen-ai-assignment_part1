"""The test database guard: the suite never empties the application database."""

from __future__ import annotations

import psycopg
from psycopg.conninfo import conninfo_to_dict, make_conninfo

import conftest
from conftest import create_test_database, is_app_database, resolved_dbname

APP = "postgresql://jeen:pw@127.0.0.1:1/jeen_rag"


def offline(monkeypatch):
    """No server: the names libpq would use are compared."""
    monkeypatch.setattr(conftest, "_connected_dbname", lambda url: None)


def test_application_database_is_refused_under_any_host_name(monkeypatch):
    offline(monkeypatch)
    assert is_app_database(APP, APP)
    assert is_app_database("postgresql://jeen:pw@localhost:1/jeen_rag", APP)
    assert is_app_database("host=127.0.0.2 port=1 dbname=jeen_rag user=jeen", APP)


def test_separate_database_is_allowed(monkeypatch):
    offline(monkeypatch)
    assert not is_app_database("postgresql://jeen:pw@127.0.0.1:1/jeen_rag_test", APP)
    assert not is_app_database("postgresql://jeen:pw@127.0.0.1:1/jeen_rag", None)


def test_missing_database_name_is_filled_in_like_libpq(monkeypatch):
    offline(monkeypatch)
    monkeypatch.setenv("PGDATABASE", "jeen_rag")
    assert resolved_dbname("postgresql://jeen:pw@127.0.0.1:1") == "jeen_rag"
    assert is_app_database("postgresql://jeen:pw@127.0.0.1:1/jeen_rag", "postgresql://jeen:pw@127.0.0.1:1")
    monkeypatch.delenv("PGDATABASE")
    assert resolved_dbname("postgresql://jeen:pw@127.0.0.1:1") == "jeen"  # then the user name


def test_database_reached_through_pgdatabase_is_refused(test_db_url, monkeypatch):
    # The app URL names no database; PostgreSQL opens the one in PGDATABASE,
    # which is the database the test URL names explicitly.
    params = conninfo_to_dict(test_db_url)
    monkeypatch.setenv("PGDATABASE", params["dbname"])
    app_url = make_conninfo(**{k: v for k, v in params.items() if k != "dbname"})
    assert is_app_database(test_db_url, app_url)


def test_first_run_with_only_a_test_url_creates_the_database(fresh_test_db):
    with psycopg.connect(fresh_test_db) as conn:
        assert conn.execute("SELECT current_database()").fetchone() == (resolved_dbname(fresh_test_db),)
    assert create_test_database(fresh_test_db, None) is False  # already exists


def test_application_database_is_not_created_for_the_tests(unused_db_url):
    assert create_test_database(unused_db_url, unused_db_url) is False
    with psycopg.connect(make_conninfo(unused_db_url, dbname="postgres")) as conn:
        assert conn.execute("SELECT 1 FROM pg_database WHERE datname = %s",
                            (resolved_dbname(unused_db_url),)).fetchone() is None
