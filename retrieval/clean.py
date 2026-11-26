"""Text cleaning and PDF paragraph reconstruction.

pypdf returns one line per visual line and usually no blank line between
paragraphs, so paragraph boundaries have to be rebuilt. Where the page layout
is known, the vertical gaps between lines decide (see ``layout_breaks``);
otherwise, and for any line the gaps cannot decide, text heuristics do.
"""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from typing import Sequence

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
# Layout: the line pitch of a page is the smallest gap between consecutive lines
# that occurs at least PITCH_MIN_COUNT times. A gap wider than
# PARAGRAPH_GAP_RATIO times the pitch is a paragraph break; a line in a font
# HEADING_SIZE_RATIO times larger than the next one is a heading and stays
# with the text below it.
PITCH_MIN_COUNT = 2
PARAGRAPH_GAP_RATIO = 1.4
HEADING_SIZE_RATIO = 1.1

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


def rebuild_pdf_paragraphs(page_text: str, breaks: Sequence[bool | None] | None = None) -> list[str]:
    """Turn one page of pypdf output into a list of paragraphs.

    ``breaks`` optionally decides, for each line of the normalized text, whether
    a paragraph ends after it (True), continues (False), or is left to the
    rules below (None); see ``layout_breaks``. It is ignored if its length does
    not match the number of lines.

    Rules for undecided lines:
    * A blank line always ends a paragraph.
    * A line that ends with terminal punctuation, is shorter than most lines on
      the page, and is followed by a line that starts a sentence (see
      ``starts_sentence``) ends a paragraph.
    * Every other line break is a soft wrap and is joined with a space.
    Lines without terminal punctuation (such as headings) therefore join the
    text that follows them, which keeps a heading with its section.
    """
    lines = normalize_text(page_text).split("\n")
    if breaks is not None and len(breaks) != len(lines):
        breaks = None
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
        ends = breaks[i] if breaks is not None else None
        if ends is None:
            ends = bool(
                nxt
                and ends_paragraph(line)
                and len(line) < SHORT_LINE_RATIO * longest
                and starts_sentence(nxt)
            )
        if ends and nxt:
            paragraphs.append(current)
            current = ""
    if current:
        paragraphs.append(current)
    return paragraphs


def layout_breaks(
    line_ys: Sequence[float | None], sizes: Sequence[float | None] | None = None
) -> list[bool | None]:
    """Decide paragraph ends from line positions; one entry per line.

    ``line_ys`` are the baselines of consecutive non-blank lines (PDF
    coordinates, growing upwards) and ``sizes`` their font sizes. Entry ``i``
    says whether a paragraph ends after line ``i``:

    * True when the gap to the next line is wider than PARAGRAPH_GAP_RATIO
      times the page's line pitch, unless line ``i`` is set in a larger font
      than the next line (a heading, kept with its text);
    * False for an ordinary line gap, even if the line ends a sentence;
    * None (undecided) for the last line, a missing position, or a gap that
      goes upwards (a new column, or a header or footer left in the text).

    A page without a repeated gap, or without a single paragraph gap, gives no
    layout evidence (for example paragraphs marked by indentation only), so
    every entry is None there.
    """
    n = len(line_ys)
    gaps: list[float | None] = [None] * n
    for i in range(n - 1):
        a, b = line_ys[i], line_ys[i + 1]
        if a is not None and b is not None and a - b > 0:
            gaps[i] = a - b
    counts = Counter(round(g * 2) / 2 for g in gaps if g is not None)
    repeated = [g for g, c in counts.items() if c >= PITCH_MIN_COUNT]
    if not repeated:
        return [None] * n
    pitch = min(repeated)
    result: list[bool | None] = []
    for i, gap in enumerate(gaps):
        if gap is None:
            result.append(None)
        elif gap > PARAGRAPH_GAP_RATIO * pitch:
            result.append(not _is_heading_line(sizes, i))
        else:
            result.append(False)
    if True not in result:
        return [None] * n
    return result


def _is_heading_line(sizes: Sequence[float | None] | None, i: int) -> bool:
    if not sizes or i + 1 >= len(sizes) or sizes[i] is None or sizes[i + 1] is None:
        return False
    return sizes[i] > HEADING_SIZE_RATIO * sizes[i + 1]


def clean_paragraph(text: str) -> str:
    """Collapse a paragraph to a single line of normalized text."""
    return " ".join(normalize_text(text).split())


def strip_page_furniture(pages: list[str]) -> list[str]:
    """Remove running headers, footers, and page numbers from each page's text.

    Returns normalized page texts; see ``furniture_lines`` for the rules.
    """
    split = [normalize_text(page).split("\n") for page in pages]
    drops = furniture_lines(split)
    return ["\n".join(line for i, line in enumerate(lines) if i not in drop) for lines, drop in zip(split, drops)]


def furniture_lines(pages: list[list[str]]) -> list[set[int]]:
    """Indexes of the header, footer, and page-number lines of each page.

    ``pages`` holds each page's normalized lines. Only the first and last
    EDGE_LINES non-empty lines of a page are candidates. A candidate is removed
    when it is only a page number ("3", "Page 3 of 10", "- 3 -") or, in
    documents of MIN_PAGES_FOR_REPEATS pages or more, when the same line (digits
    ignored, so "Page 3" matches "Page 4") sits at a page edge on at least
    REPEAT_RATIO of the pages.
    """
    edges = [_edge_indexes(lines) for lines in pages]
    repeated: set[str] = set()
    if len(pages) >= MIN_PAGES_FOR_REPEATS:
        counts = Counter(sig for lines, idx in zip(pages, edges) for sig in {_signature(lines[i]) for i in idx})
        repeated = {sig for sig, n in counts.items() if n >= REPEAT_RATIO * len(pages)}
    return [
        {i for i in idx if _PAGE_NUMBER.match(lines[i]) or _signature(lines[i]) in repeated}
        for lines, idx in zip(pages, edges)
    ]


def _edge_indexes(lines: list[str]) -> set[int]:
    filled = [i for i, line in enumerate(lines) if line]
    return set(filled[:EDGE_LINES] + filled[-EDGE_LINES:])


def _signature(line: str) -> str:
    return re.sub(r"\d+", "#", line.lower())
