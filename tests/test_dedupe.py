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


def test_empty_input():
    assert drop_near_duplicates([]) == []
