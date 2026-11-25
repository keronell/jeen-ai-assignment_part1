"""Text cleaning and PDF paragraph reconstruction.

pypdf returns one line per visual line and usually no blank line between
paragraphs, so paragraph boundaries have to be rebuilt heuristically.
"""

from __future__ import annotations

import re
import unicodedata

TERMINAL_PUNCTUATION = (".", "!", "?", ":", '."', ".'", ".”", "?”", "!”")

# A line ending in terminal punctuation is treated as a paragraph end only if it
# is noticeably shorter than the longest line on the page (the last line of a
# paragraph rarely fills the full width).
SHORT_LINE_RATIO = 0.9

_CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_SPACES = re.compile(r"[ \t ]+")


def normalize_text(text: str) -> str:
    """NFKC-normalize, drop NUL/control characters, and tidy whitespace.

    Newlines are kept so callers can still see line and paragraph structure.
    """
    text = unicodedata.normalize("NFKC", text)
    text = _CONTROL_CHARS.sub("", text)  # includes \x00, which PostgreSQL rejects
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    lines = [_SPACES.sub(" ", line).strip() for line in text.split("\n")]
    return "\n".join(lines).strip()


def ends_paragraph(text: str) -> bool:
    return text.rstrip().endswith(TERMINAL_PUNCTUATION)


def _join_lines(left: str, right: str) -> str:
    # Rejoin a word hyphenated across a line break: "recov-" + "ery".
    if left.endswith("-") and len(left) > 1 and left[-2].isalpha() and right[:1].islower():
        return left[:-1] + right
    return f"{left} {right}"


def rebuild_pdf_paragraphs(page_text: str) -> list[str]:
    """Turn one page of pypdf output into a list of paragraphs.

    Rules:
    * A blank line always ends a paragraph.
    * A line that ends with terminal punctuation, is shorter than most lines on
      the page, and is followed by a line starting with an uppercase letter or
      digit ends a paragraph.
    * Every other line break is a soft wrap and is joined with a space.
    Lines without terminal punctuation (such as headings) therefore join the
    text that follows them, which keeps a heading with its section.
    """
    lines = normalize_text(page_text).split("\n")
    longest = max((len(line) for line in lines), default=0)
    paragraphs: list[str] = []
    current = ""
    for i, line in enumerate(lines):
        if not line:
            if current:
                paragraphs.append(current)
                current = ""
            continue
        current = _join_lines(current, line) if current else line
        nxt = lines[i + 1] if i + 1 < len(lines) else ""
        if (
            nxt
            and ends_paragraph(line)
            and len(line) < SHORT_LINE_RATIO * longest
            and (nxt[0].isupper() or nxt[0].isdigit())
        ):
            paragraphs.append(current)
            current = ""
    if current:
        paragraphs.append(current)
    return paragraphs


def clean_paragraph(text: str) -> str:
    """Collapse a paragraph to a single line of normalized text."""
    return " ".join(normalize_text(text).split())
