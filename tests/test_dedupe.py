"""Unit tests for removing near-duplicate search hits."""

from __future__ import annotations

from retrieval.db import SearchHit, drop_near_duplicates


def hit(id_, text, source="docs/a.pdf", strategy="paragraph", score=0.9):
    return SearchHit(id_, "a.pdf", source, strategy, 0, 1, text, score)


PASSAGE = "Reset your password from the sign in page using the forgot password link"


def test_same_text_from_another_strategy_is_dropped():
    hits = [hit(1, PASSAGE), hit(2, PASSAGE + " and then sign in again", strategy="fixed", score=0.8)]
    assert [h.id for h in drop_near_duplicates(hits)] == [1]


def test_order_is_kept_and_better_hit_wins():
    hits = [hit(1, PASSAGE + " today", strategy="fixed"), hit(2, PASSAGE, score=0.8), hit(3, "Invoices are emailed monthly")]
    assert [h.id for h in drop_near_duplicates(hits)] == [1, 3]


def test_same_text_in_different_sources_is_kept():
    hits = [hit(1, PASSAGE), hit(2, PASSAGE, source="docs/b.pdf")]
    assert [h.id for h in drop_near_duplicates(hits)] == [1, 2]


def test_neighbouring_fixed_windows_are_kept():
    words = [f"w{i}" for i in range(220)]
    first, second = " ".join(words[:120]), " ".join(words[100:220])  # 20-word overlap
    hits = [hit(1, first, strategy="fixed"), hit(2, second, strategy="fixed")]
    assert [h.id for h in drop_near_duplicates(hits)] == [1, 2]


def test_similar_rows_of_one_strategy_are_kept():
    # Two refund-table rows share 69% of their words but give different answers.
    annual_early = "Plan: Annual | Cancel within: 14 days of purchase | Refund: The whole annual charge"
    annual_late = ("Plan: Annual | Cancel within: After 14 days | Refund: None; the plan stays active "
                   "until the term ends")
    hits = [hit(1, annual_early), hit(2, annual_late, score=0.8)]
    assert [h.id for h in drop_near_duplicates(hits)] == [1, 2]


def test_identical_text_within_one_strategy_is_dropped():
    hits = [hit(1, PASSAGE), hit(2, PASSAGE, score=0.8)]
    assert [h.id for h in drop_near_duplicates(hits)] == [1]


def test_empty_input():
    assert drop_near_duplicates([]) == []


# --- search() keeps fetching until top_k distinct hits -------------------

DISTINCT = ["Invoices are stored in the Billing section of the account dashboard",
            "Cancel the plan from Settings and the workspace stays open until renewal"]


class FakeConn:
    """Returns the first LIMIT of a fixed, already ranked row list."""

    def __init__(self, rows):
        self.rows, self.limits = rows, []

    def execute(self, sql, params):
        self.limits.append(params[-1])
        return type("Result", (), {"fetchall": lambda _: self.rows[:params[-1]]})()


def ranked_rows(copies):
    texts = [PASSAGE] * copies + DISTINCT
    return [(i, "a.pdf", "docs/a.pdf", "fixed", i, 1, t, 0.99 - i / 100) for i, t in enumerate(texts)]


def test_search_widens_the_window_when_duplicates_crowd_it():
    from retrieval.db import CANDIDATE_FACTOR, search

    conn = FakeConn(ranked_rows(copies=9))  # 3 * top_k copies, then the distinct passages
    hits = search(conn, [0.1] * 8, top_k=3)
    assert [h.chunk_text for h in hits] == [PASSAGE, *DISTINCT]
    assert conn.limits[0] == 3 * CANDIDATE_FACTOR and len(conn.limits) == 2


def test_search_stops_when_every_matching_row_was_seen():
    from retrieval.db import search

    conn = FakeConn(ranked_rows(copies=12)[:12])  # only duplicates exist
    assert [h.id for h in search(conn, [0.1] * 8, top_k=3)] == [0]
    assert conn.limits[-1] > 12


def test_search_returns_top_k_distinct_hits_from_the_database(db):
    from retrieval.config import EMBEDDING_DIM
    from retrieval.db import ChunkRow, connect, search, write_document

    def vec(*head):
        return [*head, *[0.0] * (EMBEDDING_DIM - len(head))]

    rows = [ChunkRow(PASSAGE, vec(1.0, 0.1), i, 1) for i in range(9)]
    rows += [ChunkRow(DISTINCT[0], vec(1.0, 0.0, 0.5), 9, 1), ChunkRow(DISTINCT[1], vec(1.0, 0.0, 0.0, 0.7), 10, 1)]
    with connect(db) as conn:
        write_document(conn, source_id="docs/a.pdf", filename="a.pdf", strategy="fixed",
                       content_hash="h", rows=rows, replace_source=False)
        hits = search(conn, vec(1.0), top_k=3)
        assert [h.chunk_text for h in hits] == [PASSAGE, *DISTINCT]
        # min_score is applied in SQL and still leaves only distinct passages.
        assert [h.chunk_text for h in search(conn, vec(1.0), top_k=3, min_score=0.85)] == [PASSAGE, DISTINCT[0]]
