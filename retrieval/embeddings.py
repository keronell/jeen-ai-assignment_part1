"""Gemini embeddings with batching, bounded retries, and shape checks."""

from __future__ import annotations

import time
from typing import Callable, Sequence

from retrieval.config import EMBEDDING_BATCH_SIZE, EMBEDDING_DIM, EMBEDDING_MODEL
from retrieval.errors import EmbeddingError

MAX_ATTEMPTS = 4
BACKOFF_SECONDS = 1.0
# Per-request timeout. The SDK default is no timeout, so a stalled connection
# would hang forever instead of being retried.
REQUEST_TIMEOUT_SECONDS = 60
RETRYABLE_STATUS = {408, 429, 500, 502, 503, 504}


class Embedder:
    """Gemini embedding client: documents in batches, queries one at a time.

    Every request has a timeout; timeouts, rate limits, server errors and network
    errors are retried with exponential backoff, and any failure that remains is
    raised as EmbeddingError.
    """

    def __init__(self, api_key: str, model: str = EMBEDDING_MODEL, dim: int = EMBEDDING_DIM):
        from google import genai
        from google.genai import types

        self._client = genai.Client(
            api_key=api_key,
            http_options=types.HttpOptions(timeout=REQUEST_TIMEOUT_SECONDS * 1000),  # milliseconds
        )
        self.model = model
        self.dim = dim

    def embed_documents(
        self, texts: Sequence[str], progress: Callable[[int, int], None] | None = None
    ) -> list[list[float]]:
        """Embed passages for storage (task type RETRIEVAL_DOCUMENT), in order.

        Texts are sent in batches of EMBEDDING_BATCH_SIZE; ``progress(done, total)``
        is called after each batch.
        """
        vectors: list[list[float]] = []
        for start in range(0, len(texts), EMBEDDING_BATCH_SIZE):
            vectors.extend(self._embed(texts[start:start + EMBEDDING_BATCH_SIZE], "RETRIEVAL_DOCUMENT"))
            if progress:
                progress(len(vectors), len(texts))
        return vectors

    def embed_query(self, text: str) -> list[float]:
        """Embed a search query (task type RETRIEVAL_QUERY)."""
        return self._embed([text], "RETRIEVAL_QUERY")[0]

    def _embed(self, texts: Sequence[str], task_type: str) -> list[list[float]]:
        from google.genai import errors, types

        # Input size is bounded by MAX_CHUNK_CHARS in chunking.py. (auto_truncate is
        # only accepted by Vertex AI, not the Gemini Developer API, so it is not set.)
        config = types.EmbedContentConfig(task_type=task_type, output_dimensionality=self.dim)
        for attempt in range(1, MAX_ATTEMPTS + 1):
            try:
                response = self._client.models.embed_content(
                    model=self.model, contents=list(texts), config=config
                )
                break
            except errors.APIError as exc:
                if exc.code in RETRYABLE_STATUS and attempt < MAX_ATTEMPTS:
                    time.sleep(BACKOFF_SECONDS * 2 ** (attempt - 1))
                    continue
                raise EmbeddingError(_describe_api_error(exc)) from exc
            except Exception as exc:
                if not _is_transient_network_error(exc):
                    raise EmbeddingError(
                        f"Embedding request could not be made ({type(exc).__name__})."
                    ) from exc
                if attempt < MAX_ATTEMPTS:
                    time.sleep(BACKOFF_SECONDS * 2 ** (attempt - 1))
                    continue
                raise EmbeddingError(
                    f"Embedding request failed after {MAX_ATTEMPTS} attempts ({type(exc).__name__})."
                ) from exc

        embeddings = response.embeddings or []
        if len(embeddings) != len(texts):
            raise EmbeddingError(
                f"Gemini returned {len(embeddings)} embeddings for {len(texts)} inputs."
            )
        vectors = [list(e.values or []) for e in embeddings]
        bad = [len(v) for v in vectors if len(v) != self.dim]
        if bad:
            raise EmbeddingError(f"Gemini returned vectors of size {bad[0]}, expected {self.dim}.")
        return vectors


# Base classes of the HTTP transport's (httpx2) retryable errors, matched by name
# so the transport is not imported here. NetworkError covers ConnectError and a
# connection lost mid-request (ReadError, WriteError); RemoteProtocolError is a
# server closing the connection mid-response. Configuration problems such as
# UnsupportedProtocol or ProxyError are not retried.
_TRANSIENT_BASES = {"NetworkError", "TimeoutException", "RemoteProtocolError"}


def _is_transient_network_error(exc: BaseException) -> bool:
    """Connection failures and timeouts are worth retrying; local errors are not."""
    if isinstance(exc, (ConnectionError, TimeoutError)):
        return True
    if _TRANSIENT_BASES & {cls.__name__ for cls in type(exc).__mro__}:
        return True
    name = type(exc).__name__
    return any(word in name for word in ("Timeout", "Connect", "Network", "RemoteProtocol"))


def _describe_api_error(exc) -> str:
    code = getattr(exc, "code", None)
    message = (getattr(exc, "message", "") or "").strip().rstrip(".")
    # The Gemini API answers an invalid key with HTTP 400 ("API key not valid").
    if code in (401, 403) or (code == 400 and "api key" in message.lower()):
        return "Gemini rejected the API key (check GEMINI_API_KEY in .env)."
    if code == 429:
        return "Gemini rate limit or quota exceeded; retries exhausted. Try again later."
    if code == 400:
        return f"Gemini rejected the embedding request: {message or 'bad request'}."
    if code == 404:
        return f"Embedding model '{EMBEDDING_MODEL}' was not found for this API key."
    return f"Gemini API error (HTTP {code}); retries exhausted."
