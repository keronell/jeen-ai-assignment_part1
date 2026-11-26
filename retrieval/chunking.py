"""Chunking strategies and the post-chunking size cap.

Each strategy maps a list of extracted blocks to a list of chunks in source
order. ``enforce_max_chars`` then splits any chunk longer than the cap.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Callable

from retrieval.clean import starts_sentence
from retrieval.config import MAX_CHUNK_CHARS
from retrieval.extract import Block

# Paragraphs shorter than this (headings, labels) are merged into the next one.
MIN_PARAGRAPH_WORDS = 8

# Fixed-size windows: FIXED_WINDOW_WORDS per chunk, consecutive chunks share
# FIXED_OVERLAP_WORDS words.
FIXED_WINDOW_WORDS = 120
FIXED_OVERLAP_WORDS = 20

# Sentence strategy: group whole sentences up to this many words.
SENTENCE_TARGET_WORDS = 120

# Tokens ending in "." that do not end a sentence (compared in lowercase).
ABBREVIATIONS = {
    "e.g.", "i.e.", "etc.", "vs.", "approx.", "dept.", "est.", "fig.", "no.", "nos.",
    "mr.", "mrs.", "ms.", "dr.", "prof.", "sr.", "jr.", "st.", "inc.", "ltd.", "co.",
    "corp.", "jan.", "feb.", "mar.", "apr.", "jun.", "jul.", "aug.", "sep.", "sept.",
    "oct.", "nov.", "dec.",
}
# Candidate boundary: terminal punctuation (plus closing quotes/brackets), then
# whitespace. It only counts if the following text starts a sentence
# (clean.starts_sentence), which also accepts caseless scripts such as Hebrew.
_BOUNDARY = re.compile(r"[.!?]+[\"'”’)\]]*\s+")
_INITIALISM = re.compile(r"^(?:[A-Za-z]\.)+$")  # "J.", "U.S.", "e.g."
# Where an over-long sentence may be split: after a comma, semicolon, colon or
# dash (plus closing quotes/brackets) that is followed by whitespace.
_CLAUSE_BREAK = re.compile(r"[,;:–—]+[\"'”’)\]]*(?=\s)")


@dataclass(frozen=True)
class Chunk:
    """One passage to embed; ``page`` is the 1-based PDF page it starts on (None for DOCX)."""

    text: str
    page: int | None


def paragraph_chunks(blocks: list[Block]) -> list[Chunk]:
    """One chunk per paragraph.

    Headings and very short paragraphs (under MIN_PARAGRAPH_WORDS) are carried
    forward and prepended to the next body paragraph, so a heading always stays
    with its section, however long the heading is.
    """
    chunks: list[Chunk] = []
    pending: Block | None = None
    for block in blocks:
        if pending is not None:
            merged = Block(f"{pending.text} {block.text}", pending.page)
        else:
            merged = block
        if block.heading or len(block.text.split()) < MIN_PARAGRAPH_WORDS:
            pending = merged
            continue
        pending = None
        chunks.append(Chunk(merged.text, merged.page))
    if pending is not None:  # trailing short paragraph: attach to the previous chunk
        if chunks:
            last = chunks.pop()
            chunks.append(Chunk(f"{last.text} {pending.text}", last.page))
        else:
            chunks.append(Chunk(pending.text, pending.page))
    return chunks


def fixed_chunks(
    blocks: list[Block],
    window: int = FIXED_WINDOW_WORDS,
    overlap: int = FIXED_OVERLAP_WORDS,
) -> list[Chunk]:
    """Sliding windows of ``window`` words; consecutive windows share ``overlap`` words.

    Words are counted across the whole document, ignoring paragraph breaks. The
    final partial window is kept, and no window is emitted once the previous one
    already reached the end of the text (so the tail is never pure overlap).
    """
    if not 0 <= overlap < window:
        raise ValueError("overlap must be >= 0 and smaller than window")
    words: list[tuple[str, int | None]] = [
        (word, block.page) for block in blocks for word in block.text.split()
    ]
    step = window - overlap
    chunks: list[Chunk] = []
    start = 0
    while start < len(words):
        piece = words[start:start + window]
        chunks.append(Chunk(" ".join(w for w, _ in piece), piece[0][1]))
        if start + window >= len(words):
            break
        start += step
    return chunks


def split_sentences(text: str) -> list[str]:
    """Split text into sentences, keeping punctuation with its sentence.

    A boundary is terminal punctuation followed by whitespace and text that
    starts a sentence: a capital letter, a digit, or a letter from a caseless
    script such as Hebrew, optionally after an opening quote. Known abbreviations ("e.g.", "Dr.") and
    initials ("J.", "U.S.") do not end a sentence. Text after the last boundary
    is kept even without final punctuation.
    """
    sentences: list[str] = []
    start = 0
    for match in _BOUNDARY.finditer(text):
        end = match.end()
        if not starts_sentence(text[end:]):
            continue
        candidate = text[start:end].strip()
        last_token = candidate.split()[-1] if candidate else ""
        if last_token.lower() in ABBREVIATIONS or _INITIALISM.match(last_token):
            continue
        sentences.append(candidate)
        start = end
    tail = text[start:].strip()
    if tail:
        sentences.append(tail)
    return sentences


def split_long_sentence(sentence: str, max_chars: int = MAX_CHUNK_CHARS) -> list[str]:
    """Split a sentence longer than ``max_chars`` at clause boundaries.

    Each piece ends at the last clause break (``,`` ``;`` ``:`` or a dash,
    followed by whitespace) that fits under the cap. Without one, it ends at the
    last whitespace, and text with no whitespace is cut exactly at the cap.
    A sentence within the cap is returned unchanged.
    """
    pieces: list[str] = []
    rest = sentence
    while len(rest) > max_chars:
        window = rest[:max_chars + 1]  # the extra character lets a break end exactly at the cap
        cut = max((m.end() for m in _CLAUSE_BREAK.finditer(window)), default=0)
        if cut == 0:
            cut = max((i for i in range(1, max_chars + 1) if window[i].isspace()), default=max_chars)
        pieces.append(rest[:cut].rstrip())
        rest = rest[cut:].lstrip()
    if rest:
        pieces.append(rest)
    return pieces


def sentence_chunks(
    blocks: list[Block], target: int = SENTENCE_TARGET_WORDS, max_chars: int = MAX_CHUNK_CHARS
) -> list[Chunk]:
    """Group consecutive whole sentences into chunks of up to ``target`` words.

    A sentence longer than ``target`` words becomes its own chunk. A group also
    stays within ``max_chars``, so the character cap applied afterwards never
    cuts a sentence. Only a single sentence longer than ``max_chars`` is split,
    at clause boundaries (see ``split_long_sentence``). Groups may span
    paragraph boundaries.
    """
    chunks: list[Chunk] = []
    current: list[str] = []
    current_words = 0
    current_chars = 0
    current_page: int | None = None
    for block in blocks:
        for sentence in split_sentences(block.text):
            for unit in split_long_sentence(sentence, max_chars):
                n = len(unit.split())
                if current and (current_words + n > target or current_chars + 1 + len(unit) > max_chars):
                    chunks.append(Chunk(" ".join(current), current_page))
                    current, current_words = [], 0
                if not current:
                    current_page = block.page
                    current_chars = -1  # no joining space before the first unit
                current.append(unit)
                current_words += n
                current_chars += 1 + len(unit)
    if current:
        chunks.append(Chunk(" ".join(current), current_page))
    return chunks


STRATEGIES: dict[str, Callable[[list[Block]], list[Chunk]]] = {
    "fixed": fixed_chunks,
    "sentence": sentence_chunks,
    "paragraph": paragraph_chunks,
}


def split_text(text: str, max_chars: int = MAX_CHUNK_CHARS) -> list[str]:
    """Split text into pieces of at most ``max_chars`` characters.

    Prefers the last whitespace boundary before the cap; the whitespace run at
    that boundary is dropped. Text with no whitespace before the cap (a long
    URL or unbroken string) is cut exactly at the cap, so concatenating those
    pieces reproduces the input.
    """
    if max_chars <= 0:
        raise ValueError("max_chars must be positive")
    pieces: list[str] = []
    rest = text
    while len(rest) > max_chars:
        cut = -1
        for i in range(max_chars, 0, -1):  # whitespace at index i ends the piece at i
            if rest[i].isspace():
                cut = i
                break
        if cut <= 0:
            pieces.append(rest[:max_chars])
            rest = rest[max_chars:]
        else:
            pieces.append(rest[:cut].rstrip())
            rest = rest[cut:].lstrip()
    if rest:
        pieces.append(rest)
    return [p for p in pieces if p]


def enforce_max_chars(chunks: list[Chunk], max_chars: int = MAX_CHUNK_CHARS) -> list[Chunk]:
    """Split every chunk longer than ``max_chars`` (see ``split_text``), keeping order and page."""
    out: list[Chunk] = []
    for chunk in chunks:
        out.extend(Chunk(piece, chunk.page) for piece in split_text(chunk.text, max_chars))
    for chunk in out:
        if not chunk.text.strip() or len(chunk.text) > max_chars:
            raise AssertionError("chunk size check failed")  # programming error, never expected
    return out


def chunk_blocks(blocks: list[Block], strategy: str) -> list[Chunk]:
    """Apply the named strategy, then the character cap. Raises ValueError for an unknown name."""
    try:
        splitter = STRATEGIES[strategy]
    except KeyError:
        raise ValueError(f"Unknown strategy: {strategy}") from None
    return enforce_max_chars(splitter(blocks))
