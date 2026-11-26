"""The test database guard: the suite never empties the application database."""

from __future__ import annotations

from conftest import is_app_database

APP = "postgresql://jeen:pw@127.0.0.1:5432/jeen_rag"


def test_application_database_is_refused_under_any_host_name():
    assert is_app_database(APP, APP)
    assert is_app_database("postgresql://jeen:pw@localhost/jeen_rag", APP)
    assert is_app_database("host=db dbname=jeen_rag user=jeen", APP)


def test_separate_database_is_allowed():
    assert not is_app_database("postgresql://jeen:pw@127.0.0.1:5432/jeen_rag_test", APP)
    assert not is_app_database("postgresql://jeen:pw@127.0.0.1:5432/jeen_rag", None)
