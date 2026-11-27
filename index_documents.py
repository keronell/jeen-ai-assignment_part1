"""Index a PDF or DOCX file into PostgreSQL/pgvector for semantic search.

Example:
    python index_documents.py --file ./docs/support-guide.pdf --strategy paragraph
"""

from __future__ import annotations

import argparse
import hashlib
import sys
from pathlib import Path

from retrieval.chunking import STRATEGIES, chunk_blocks
from retrieval.cli import run_cli, use_utf8_output
from retrieval.config import EMBEDDING_BATCH_SIZE, PROJECT_ROOT, STRATEGY_NAMES, load_settings
from retrieval.db import ChunkRow, connect, source_state, write_document
from retrieval.embeddings import Embedder
from retrieval.extract import extract_blocks, validate_input_path


def compute_source_id(path: Path, source_root: Path) -> str:
    """Path relative to the source root with forward slashes; absolute path if outside it."""
    resolved = path.resolve()
    try:
        return resolved.relative_to(source_root.resolve()).as_posix()
    except ValueError:
        return resolved.as_posix()


def sha256_of(path: Path) -> str:
    """SHA-256 of the file's bytes, read in 1 MiB blocks; identifies a document version."""
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def print_progress(done: int, total: int) -> None:
    """Report embedding progress for documents that need several Gemini batches."""
    print(f"  Embedded {done}/{total} chunk(s)...", flush=True)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse the command line: --file, --strategy, and optional --source-root."""
    parser = argparse.ArgumentParser(description="Index a PDF or DOCX file for semantic search.")
    parser.add_argument("--file", required=True, type=Path, help="Path to a .pdf or .docx file")
    parser.add_argument(
        "--strategy", required=True, choices=STRATEGY_NAMES, help="Chunking strategy"
    )
    parser.add_argument(
        "--source-root",
        type=Path,
        default=PROJECT_ROOT,
        help="Root used to derive the stable source ID (default: the repository root). "
        "Use one source root per database.",
    )
    return parser.parse_args(argv)


def run(args: argparse.Namespace) -> None:
    """Index one file: validate, extract, chunk, check the stored version, embed, and write.

    Every free local check and the database check run before the paid Gemini call.
    Failures are raised as AppError subclasses.
    """
    path: Path = args.file
    strategy: str = args.strategy

    # 1. Validate, identify, extract, chunk: all local and cheap.
    validate_input_path(path)
    settings = load_settings(require_gemini=True)
    source_id = compute_source_id(path, args.source_root)
    content_hash = sha256_of(path)
    blocks = extract_blocks(path)
    chunks = chunk_blocks(blocks, strategy)

    # 2. Connect and apply the version rule before any Gemini call.
    with connect(settings.postgres_url) as conn:
        current_hash, strategies = source_state(conn, source_id)
        if current_hash == content_hash and strategy in strategies:
            print(f"Already indexed: {path.name} ({source_id}) with strategy '{strategy}'. Nothing to do.")
            return
        # write_document re-applies the version rule under a per-source lock, in
        # case another run changes the stored rows while this one is embedding.

        # 3. Embed.
        print(f"Embedding {len(chunks)} chunk(s) from {path.name} using '{strategy}' strategy...")
        vectors = Embedder(settings.gemini_api_key).embed_documents(
            [c.text for c in chunks], progress=print_progress if len(chunks) > EMBEDDING_BATCH_SIZE else None
        )

        # 4. Write in one transaction.
        rows = [
            ChunkRow(chunk_text=c.text, embedding=v, chunk_index=i, page_number=c.page)
            for i, (c, v) in enumerate(zip(chunks, vectors))
        ]
        result = write_document(
            conn,
            source_id=source_id,
            filename=path.name,
            strategy=strategy,
            content_hash=content_hash,
            rows=rows,
            # Checked under the lock: if the file changed since it was hashed,
            # a newer version may already be stored and must not be replaced.
            still_current=lambda: path.is_file() and sha256_of(path) == content_hash,
        )

    if not result.written:
        print(f"Already indexed by another run: {path.name} ({source_id}) with strategy '{strategy}'. "
              "Nothing written.")
        return
    note = f" Replaced {result.deleted} chunk(s) from the previous version." if result.deleted else ""
    print(f"Indexed {path.name} ({source_id}): {len(rows)} chunk(s) committed, strategy '{strategy}'.{note}")


def main(argv: list[str] | None = None) -> int:
    """Parse arguments, run, and return the process exit code (see retrieval/errors.py)."""
    use_utf8_output()
    args = parse_args(argv)
    return run_cli(lambda: run(args))


if __name__ == "__main__":
    sys.exit(main())
