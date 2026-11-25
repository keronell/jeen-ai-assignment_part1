"""Shared error handling for the command-line entry points."""

from __future__ import annotations

import os
import sys
from typing import Callable

from retrieval.errors import AppError

EXIT_UNEXPECTED = 1
EXIT_INTERRUPTED = 130  # conventional exit code for Ctrl+C


def run_cli(action: Callable[[], None]) -> int:
    """Run ``action`` and turn every failure into one line on stderr and an exit code.

    Expected failures (AppError) print their message and return their exit code.
    Ctrl+C returns 130. Anything else is reported as an unexpected error, exit 1,
    with secrets removed from the message, instead of a raw traceback.
    """
    try:
        action()
    except AppError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return exc.exit_code
    except KeyboardInterrupt:
        print("Interrupted.", file=sys.stderr)
        return EXIT_INTERRUPTED
    except Exception as exc:
        detail = redact(str(exc).strip())
        print(f"Unexpected error ({type(exc).__name__}){': ' + detail if detail else ''}", file=sys.stderr)
        return EXIT_UNEXPECTED
    return 0


def redact(text: str) -> str:
    """Replace the Gemini key, the PostgreSQL URL, and its password with ***."""
    for secret in sorted(_secrets(), key=len, reverse=True):
        text = text.replace(secret, "***")
    return text


def _secrets() -> set[str]:
    from dotenv import load_dotenv

    from retrieval.config import PROJECT_ROOT

    load_dotenv(PROJECT_ROOT / ".env")  # as load_settings does; real env vars still win
    values ={os.getenv("GEMINI_API_KEY", "").strip(), os.getenv("POSTGRES_URL", "").strip()}
    url = os.getenv("POSTGRES_URL", "").strip()
    if url:
        try:
            from psycopg.conninfo import conninfo_to_dict

            values.add(str(conninfo_to_dict(url).get("password") or ""))
        except Exception:  # an unparsable URL has no password to extract
            pass
    return {v for v in values if len(v) >= 4}  # never blank out short, common substrings
