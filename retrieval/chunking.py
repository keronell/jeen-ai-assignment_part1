"""Chunking strategies and the post-chunking size cap.

Each strategy maps a list of extracted blocks to a list of chunks in source
order. ``enforce_max_chars`` then splits any chunk longer than the cap.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from retrieval.config import MAX_CHUNK_CHARS
from retrieval.extract import Block

# Paragraphs shorter than this (headings, labels) are merged into the next one.
MIN_PARAGRAPH_WORDS = 8


@dataclass(frozen=True)
class Chunk:
    text: str
    page: int | None


def paragraph_chunks(blocks: list[Block]) -> list[Chunk]:
    """One chunk per paragraph; very short paragraphs merge into the next."""
    chunks: list[Chunk] = []
    pending: Block | None = None
    for block in blocks:
        if pending is not None:
            block = Block(f"{pending.text} {block.text}", pending.page)
            pending = None
        if len(block.text.split()) < MIN_PARAGRAPH_WORDS:
            pending = block
            continue
        chunks.append(Chunk(block.text, block.page))
    if pending is not None:  # trailing short paragraph: attach to the previous chunk
        if chunks:
            last = chunks.pop()
            chunks.append(Chunk(f"{last.text} {pending.text}", last.page))
        else:
            chunks.append(Chunk(pending.text, pending.page))
    return chunks


STRATEGIES: dict[str, Callable[[list[Block]], list[Chunk]]] = {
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
    out: list[Chunk] = []
    for chunk in chunks:
        out.extend(Chunk(piece, chunk.page) for piece in split_text(chunk.text, max_chars))
    for chunk in out:
        if not chunk.text.strip() or len(chunk.text) > max_chars:
            raise AssertionError("chunk size check failed")  # programming error, never expected
    return out


def chunk_blocks(blocks: list[Block], strategy: str) -> list[Chunk]:
    try:
        splitter = STRATEGIES[strategy]
    except KeyError:
        raise ValueError(f"Unknown strategy: {strategy}") from None
    return enforce_max_chars(splitter(blocks))
