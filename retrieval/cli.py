"""Shared error handling for the command-line entry points."""

from __future__ import annotations

import os
import re
import sys
from typing import Callable

from retrieval.errors import AppError

EXIT_UNEXPECTED = 1
EXIT_INTERRUPTED = 130  # conventional exit code for Ctrl+C


def use_utf8_output() -> None:
    """Write stdout and stderr as UTF-8.

    Before Python 3.15, Windows encodes redirected output (``> out.txt``, pipes)
    with the locale code page, such as cp1252, which cannot encode Hebrew or
    curly quotes and raises UnicodeEncodeError.
    """
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError, OSError):  # replaced or already-used streams
            pass


def run_cli(action: Callable[[], None]) -> int:
    """Run ``action`` and turn every failure into one line on stderr and an exit code.

    Expected failures (AppError) print their message and return their exit code.
    Ctrl+C returns 130. Anything else is reported as an unexpected error, exit 1,
    instead of a raw traceback. Secrets are removed from every message, since
    expected errors can quote what a service said (a Gemini or PostgreSQL
    diagnostic) and that text can contain the key or the password.
    """
    try:
        action()
    except AppError as exc:
        print(f"Error: {redact(str(exc))}", file=sys.stderr)
        return exc.exit_code
    except KeyboardInterrupt:
        print("Interrupted.", file=sys.stderr)
        return EXIT_INTERRUPTED
    except Exception as exc:
        detail = redact(str(exc).strip())
        print(f"Unexpected error ({type(exc).__name__}){': ' + detail if detail else ''}", file=sys.stderr)
        return EXIT_UNEXPECTED
    return 0


# Secrets shorter than this are replaced only where they stand alone, so a
# short password such as "abc" does not blank out part of ordinary words.
SHORT_SECRET_CHARS = 4


def redact(text: str) -> str:
    """Replace the Gemini key, the PostgreSQL URL, and its password with ***.

    Secrets of SHORT_SECRET_CHARS or more are replaced wherever they appear.
    Shorter ones are replaced wherever no letter or digit touches them.
    """
    for secret in sorted(_secrets(), key=len, reverse=True):
        if len(secret) >= SHORT_SECRET_CHARS:
            text = text.replace(secret, "***")
        else:
            text = re.sub(rf"(?<![^\W_]){re.escape(secret)}(?![^\W_])", "***", text)
    return text


def _secrets() -> set[str]:
    from dotenv import load_dotenv

    from retrieval.config import PROJECT_ROOT

    load_dotenv(PROJECT_ROOT / ".env")  # as load_settings does; real env vars still win
    values = {os.getenv("GEMINI_API_KEY", "").strip(), os.getenv("POSTGRES_URL", "").strip()}
    url = os.getenv("POSTGRES_URL", "").strip()
    if url:
        try:
            from psycopg.conninfo import conninfo_to_dict

            values.add(str(conninfo_to_dict(url).get("password") or ""))
        except Exception:  # an unparsable URL has no password to extract
            pass
    return {v for v in values if v}
