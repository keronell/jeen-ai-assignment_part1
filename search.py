"""Semantic search over indexed document chunks.

Example:
    python search.py --query "login issue" --top-k 3
"""

from __future__ import annotations

import argparse
import sys
import textwrap

from retrieval.config import load_settings
from retrieval.db import connect, count_chunks, search
from retrieval.embeddings import Embedder
from retrieval.errors import AppError


def positive_int(value: str) -> int:
    try:
        number = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError("must be a positive integer") from None
    if number < 1:
        raise argparse.ArgumentTypeError("must be a positive integer")
    return number


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Search indexed documents by meaning.")
    parser.add_argument("--query", required=True, help="Natural-language search query")
    parser.add_argument("--top-k", type=positive_int, default=3, help="Number of results (default 3)")
    parser.add_argument(
        "--min-score", type=float, default=None,
        help="Only return passages with cosine similarity >= this value (optional)",
    )
    parser.add_argument("--strategy", choices=["fixed", "sentence", "paragraph"], help="Only search this strategy")
    parser.add_argument("--filename", help="Only search chunks from this file name (basename)")
    args = parser.parse_args(argv)
    if not args.query.strip():
        parser.error("--query must not be blank")
    return args


def run(args: argparse.Namespace) -> None:
    settings = load_settings(require_gemini=True)
    with connect(settings.postgres_url) as conn:
        if count_chunks(conn, args.strategy, args.filename) == 0:
            if args.strategy or args.filename:
                print("No indexed chunks match the given filters. Check --strategy / --filename.")
            else:
                print("No documents are indexed yet. Run index_documents.py first, e.g.:\n"
                      "  python index_documents.py --file ./docs/support-guide.pdf --strategy paragraph")
            return
        query_vector = Embedder(settings.gemini_api_key).embed_query(args.query.strip())
        hits = search(conn, query_vector, args.top_k, args.min_score, args.strategy, args.filename)

    if not hits:
        print(f"No relevant passages found for this query (min score {args.min_score}).")
        return

    print(f'Top {len(hits)} result(s) for "{args.query.strip()}":\n')
    for rank, hit in enumerate(hits, start=1):
        page = f", page {hit.page_number}" if hit.page_number else ""
        print(f"#{rank}  similarity {hit.similarity:.4f}  |  {hit.filename}{page}  |  "
              f"strategy={hit.split_strategy}  chunk={hit.chunk_index}  id={hit.id}")
        print(textwrap.indent(textwrap.fill(hit.chunk_text, width=96), "    "))
        print()


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        run(args)
    except AppError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return exc.exit_code
    return 0


if __name__ == "__main__":
    sys.exit(main())
