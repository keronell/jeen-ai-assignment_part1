"""Application errors and the exit codes the CLIs return for them.

Every expected failure is raised as a subclass of ``AppError``. The CLIs catch
``AppError``, print its message (never secrets), and exit with ``exit_code``.

Exit codes:
    0  success (including "already indexed" and empty search results)
    1  unexpected error (reported in one line, secrets removed; see retrieval/cli.py)
    2  invalid command-line arguments (argparse)
    3  configuration error (.env missing a required variable)
    4  input error (missing file, unsupported type, corrupt or unreadable file,
       or a file that changed while it was being indexed)
    5  document has no extractable text
    6  embedding failure (Gemini API)
    7  database failure (connection, schema, or write)
  130  interrupted with Ctrl+C
"""

from __future__ import annotations


class AppError(Exception):
    """Base class for expected failures; the CLI prints the message and exits with ``exit_code``."""

    exit_code = 1


class ConfigError(AppError):
    """A required setting (GEMINI_API_KEY, POSTGRES_URL) is missing."""

    exit_code = 3


class InputFileError(AppError):
    """The input file is missing, unsupported, corrupt, or encrypted."""

    exit_code = 4


class StaleVersionError(InputFileError):
    """The file changed while it was being indexed; the version read is no longer current."""


class NoTextError(AppError):
    """The document contains no extractable text (e.g. a scanned PDF)."""

    exit_code = 5


class EmbeddingError(AppError):
    """The Gemini embedding request failed (after retries where they apply)."""

    exit_code = 6


class DatabaseError(AppError):
    """PostgreSQL could not be reached, or a query or write failed."""

    exit_code = 7
