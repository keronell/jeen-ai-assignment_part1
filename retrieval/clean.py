"""Text cleaning and PDF paragraph reconstruction.

pypdf returns one line per visual line and usually no blank line between
paragraphs, so paragraph boundaries have to be rebuilt heuristically.
"""

from __future__ import annotations

import re
import unicodedata
from collections import Counter

TERMINAL_PUNCTUATION = (".", "!", "?", ":", '."', ".'", ".”", "?”", "!”")

# A line ending in terminal punctuation is treated as a paragraph end only if it
# is noticeably shorter than the longest line on the page (the last line of a
# paragraph rarely fills the full width).
SHORT_LINE_RATIO = 0.9

_CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_OPENERS = "\"'“‘(["  # may precede the first letter of a sentence
_SPACES = re.compile(r"[ \t ]+")


# Page furniture (running headers/footers, page numbers) is only looked for in
# the first and last EDGE_LINES lines of each page. A line counts as a running
# header/footer when, ignoring digits, it appears there on at least
# REPEAT_RATIO of the pages of a document with MIN_PAGES_FOR_REPEATS or more pages.
EDGE_LINES = 2
REPEAT_RATIO = 0.6
MIN_PAGES_FOR_REPEATS = 3
_PAGE_NUMBER = re.compile(
    r"^(?:page|p\.|עמוד)?\s*[-–—]?\s*\d+\s*(?:(?:of|/|מתוך)\s*\d+)?\s*[-–—]?$", re.IGNORECASE
)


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
    """True if the text ends with sentence-final punctuation."""
    return text.rstrip().endswith(TERMINAL_PUNCTUATION)


def starts_sentence(text: str) -> bool:
    """True if ``text`` begins the way a new sentence or paragraph can.

    That is a digit, an uppercase letter, or a letter from a script without
    letter case (Hebrew, Arabic, CJK, ...), optionally after an opening quote
    or bracket. A lowercase Latin letter does not start a sentence, which keeps
    "approx. ten" or "a.m. on" together.
    """
    stripped = text.lstrip(_OPENERS)
    if not stripped:
        return False
    first = stripped[0]
    return first.isdigit() or (first.isalpha() and not first.islower())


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
      the page, and is followed by a line that starts a sentence (see
      ``starts_sentence``) ends a paragraph.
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
            and starts_sentence(nxt)
        ):
            paragraphs.append(current)
            current = ""
    if current:
        paragraphs.append(current)
    return paragraphs


def clean_paragraph(text: str) -> str:
    """Collapse a paragraph to a single line of normalized text."""
    return " ".join(normalize_text(text).split())


def strip_page_furniture(pages: list[str]) -> list[str]:
    """Remove running headers, footers, and page numbers from each page's text.

    Only the first and last EDGE_LINES non-empty lines of a page are candidates.
    A candidate is removed when it is only a page number ("3", "Page 3 of 10",
    "- 3 -") or, in documents of MIN_PAGES_FOR_REPEATS pages or more, when the
    same line (digits ignored, so "Page 3" matches "Page 4") sits at a page edge
    on at least REPEAT_RATIO of the pages. Returns normalized page texts.
    """
    split = [normalize_text(page).split("\n") for page in pages]
    edges = [_edge_indexes(lines) for lines in split]
    repeated: set[str] = set()
    if len(pages) >= MIN_PAGES_FOR_REPEATS:
        counts = Counter(sig for lines, idx in zip(split, edges) for sig in {_signature(lines[i]) for i in idx})
        repeated = {sig for sig, n in counts.items() if n >= REPEAT_RATIO * len(pages)}
    cleaned = []
    for lines, idx in zip(split, edges):
        drop = {i for i in idx if _PAGE_NUMBER.match(lines[i]) or _signature(lines[i]) in repeated}
        cleaned.append("\n".join(line for i, line in enumerate(lines) if i not in drop))
    return cleaned


def _edge_indexes(lines: list[str]) -> set[int]:
    filled = [i for i, line in enumerate(lines) if line]
    return set(filled[:EDGE_LINES] + filled[-EDGE_LINES:])


def _signature(line: str) -> str:
    return re.sub(r"\d+", "#", line.lower())
