"""Configuration loaded from the environment and the project's .env file.

Secrets are only read here and are never printed or logged.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

from retrieval.errors import ConfigError

PROJECT_ROOT = Path(__file__).resolve().parent.parent

EMBEDDING_MODEL = "gemini-embedding-001"
EMBEDDING_DIM = 768
EMBEDDING_BATCH_SIZE = 100
MAX_CHUNK_CHARS = 1500

# Stored on every row. Increase it when a change to extraction or chunking
# alters chunk text or page numbers, so rows written by the older code are
# re-indexed instead of reported as already indexed. Rows from before this
# column existed count as version 1.
# 2: chunks starting partway through a paragraph that crosses pages report
#    the page they start on.
CHUNKER_VERSION = 2

# Chunking strategies, in the order they are listed in --help.
STRATEGY_NAMES = ("fixed", "sentence", "paragraph")


@dataclass(frozen=True)
class Settings:
    """Connection settings read from the environment / .env. Never printed."""

    gemini_api_key: str | None
    postgres_url: str

    def __repr__(self) -> str:  # never expose secrets through repr()
        return "Settings(gemini_api_key=***, postgres_url=***)"


def load_settings(require_gemini: bool = True) -> Settings:
    """Load settings from the environment, falling back to PROJECT_ROOT/.env."""
    load_dotenv(PROJECT_ROOT / ".env")
    key = os.getenv("GEMINI_API_KEY", "").strip() or None
    url = os.getenv("POSTGRES_URL", "").strip()
    missing = []
    if require_gemini and not key:
        missing.append("GEMINI_API_KEY")
    if not url:
        missing.append("POSTGRES_URL")
    if missing:
        raise ConfigError(
            f"Missing required setting(s): {', '.join(missing)}. "
            "Copy .env.example to .env and fill in the values."
        )
    return Settings(gemini_api_key=key, postgres_url=url)
