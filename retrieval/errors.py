"""Application errors and the exit codes the CLIs return for them.

Every expected failure is raised as a subclass of ``AppError``. The CLIs catch
``AppError``, print its message (never secrets), and exit with ``exit_code``.

Exit codes:
    0  success (including "already indexed" and empty search results)
    1  unexpected error
    2  invalid command-line arguments (argparse)
    3  configuration error (.env missing a required variable)
    4  input error (missing file, unsupported type, corrupt or unreadable file)
    5  document has no extractable text
    6  embedding failure (Gemini API)
    7  database failure (connection, schema, or write)
"""

from __future__ import annotations


class AppError(Exception):
    exit_code = 1


class ConfigError(AppError):
    exit_code = 3


class InputFileError(AppError):
    exit_code = 4


class NoTextError(AppError):
    exit_code = 5


class EmbeddingError(AppError):
    exit_code = 6


class DatabaseError(AppError):
    exit_code = 7
