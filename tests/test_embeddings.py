"""Embedder behavior: batching, retries, and response checks (Gemini client faked)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from google.genai import errors

from retrieval import embeddings
from retrieval.embeddings import Embedder
from retrieval.errors import EmbeddingError


class FakeModels:
    def __init__(self, script):
        self.script = list(script)  # each item: Exception to raise, or "ok", or a callable(texts)
        self.calls = []

    def embed_content(self, model, contents, config):
        self.calls.append(SimpleNamespace(model=model, contents=contents, config=config))
        step = self.script.pop(0) if self.script else "ok"
        if isinstance(step, Exception):
            raise step
        if callable(step):
            return step(contents)
        return SimpleNamespace(embeddings=[SimpleNamespace(values=[0.1] * 768) for _ in contents])


def make_embedder(script) -> tuple[Embedder, FakeModels]:
    emb = Embedder.__new__(Embedder)
    models = FakeModels(script)
    emb._client = SimpleNamespace(models=models)
    emb.model = "gemini-embedding-001"
    emb.dim = 768
    return emb, models


def api_error(cls, code, message):
    return cls(code, {"error": {"code": code, "message": message, "status": "X"}})


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    monkeypatch.setattr(embeddings.time, "sleep", lambda s: None)


def test_document_and_query_task_types_and_dimensions():
    emb, models = make_embedder([])
    emb.embed_documents(["a", "b"])
    emb.embed_query("q")
    assert models.calls[0].config.task_type == "RETRIEVAL_DOCUMENT"
    assert models.calls[1].config.task_type == "RETRIEVAL_QUERY"
    assert all(c.config.output_dimensionality == 768 for c in models.calls)


def test_documents_are_sent_in_batches(monkeypatch):
    monkeypatch.setattr(embeddings, "EMBEDDING_BATCH_SIZE", 2)
    emb, models = make_embedder([])
    vectors = emb.embed_documents(["a", "b", "c", "d", "e"])
    assert [len(c.contents) for c in models.calls] == [2, 2, 1]
    assert len(vectors) == 5


def test_transient_server_error_is_retried():
    emb, models = make_embedder([api_error(errors.ServerError, 503, "unavailable"),
                                 api_error(errors.ClientError, 429, "rate limited")])
    assert len(emb.embed_query("q")) == 768
    assert len(models.calls) == 3


def test_retries_are_bounded():
    emb, models = make_embedder([api_error(errors.ServerError, 503, "unavailable")] * 10)
    with pytest.raises(EmbeddingError, match="retries exhausted"):
        emb.embed_query("q")
    assert len(models.calls) == embeddings.MAX_ATTEMPTS


def test_invalid_key_is_reported_without_retry():
    emb, models = make_embedder([api_error(errors.ClientError, 400, "API key not valid. Please pass a valid API key.")])
    with pytest.raises(EmbeddingError) as exc:
        emb.embed_query("q")
    assert str(exc.value) == "Gemini rejected the API key (check GEMINI_API_KEY in .env)."
    assert len(models.calls) == 1


def test_other_bad_request_is_not_retried():
    emb, models = make_embedder([api_error(errors.ClientError, 400, "Request payload size exceeds the limit.")])
    with pytest.raises(EmbeddingError, match="Request payload size exceeds the limit\\.$"):
        emb.embed_query("q")
    assert len(models.calls) == 1


def test_network_error_is_retried():
    emb, models = make_embedder([ConnectionError("reset"), TimeoutError("slow")])
    emb.embed_query("q")
    assert len(models.calls) == 3


def test_local_error_is_not_retried():
    emb, models = make_embedder([ValueError("bad config")])
    with pytest.raises(EmbeddingError, match="could not be made"):
        emb.embed_query("q")
    assert len(models.calls) == 1


def test_wrong_number_of_vectors_is_rejected():
    emb, _ = make_embedder([lambda texts: SimpleNamespace(embeddings=[SimpleNamespace(values=[0.0] * 768)])])
    with pytest.raises(EmbeddingError, match="1 embeddings for 2 inputs"):
        emb.embed_documents(["a", "b"])


def test_wrong_dimension_is_rejected():
    emb, _ = make_embedder([lambda texts: SimpleNamespace(embeddings=[SimpleNamespace(values=[0.0] * 3072)])])
    with pytest.raises(EmbeddingError, match="size 3072, expected 768"):
        emb.embed_query("q")


def test_client_is_created_with_a_request_timeout(monkeypatch):
    from google import genai

    created = {}
    monkeypatch.setattr(genai, "Client", lambda **kwargs: created.update(kwargs))
    Embedder("key")
    assert created["http_options"].timeout == embeddings.REQUEST_TIMEOUT_SECONDS * 1000


def test_request_timeout_is_retried_then_reported():
    class ReadTimeout(Exception):  # the name httpx gives a stalled request
        pass

    emb, models = make_embedder([ReadTimeout()] * 4)
    with pytest.raises(EmbeddingError, match=r"failed after 4 attempts \(ReadTimeout\)"):
        emb.embed_query("q")
    assert len(models.calls) == 4


def test_progress_is_reported_after_each_batch(monkeypatch):
    monkeypatch.setattr(embeddings, "EMBEDDING_BATCH_SIZE", 2)
    emb, _ = make_embedder([])
    seen = []
    emb.embed_documents(["a", "b", "c", "d", "e"], progress=lambda done, total: seen.append((done, total)))
    assert seen == [(2, 5), (4, 5), (5, 5)]


@pytest.mark.parametrize("name", ["ReadError", "WriteError", "CloseError", "ConnectError",
                                  "RemoteProtocolError", "ReadTimeout", "PoolTimeout"])
def test_transport_errors_mid_request_are_retried(name):
    import httpx2

    emb, models = make_embedder([getattr(httpx2, name)("connection lost")])
    assert len(emb.embed_query("q")) == 768
    assert len(models.calls) == 2


@pytest.mark.parametrize("name", ["UnsupportedProtocol", "ProxyError", "LocalProtocolError"])
def test_transport_configuration_errors_are_not_retried(name):
    import httpx2

    emb, models = make_embedder([getattr(httpx2, name)("misconfigured")])
    with pytest.raises(EmbeddingError, match="could not be made"):
        emb.embed_query("q")
    assert len(models.calls) == 1
