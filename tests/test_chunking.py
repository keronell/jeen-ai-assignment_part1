"""Unit tests for the chunking strategies and the character cap."""

from __future__ import annotations

import pytest

from retrieval.chunking import (
    MAX_CHUNK_CHARS,
    Chunk,
    chunk_blocks,
    enforce_max_chars,
    fixed_chunks,
    paragraph_chunks,
    sentence_chunks,
    split_long_sentence,
    split_sentences,
    split_text,
)
from retrieval.extract import Block


def words(n: int, start: int = 1) -> str:
    return " ".join(f"w{i}" for i in range(start, start + n))


# --- fixed ---------------------------------------------------------------

def test_fixed_121_words_second_chunk_is_words_101_to_121():
    chunks = fixed_chunks([Block(words(121), 1)])
    assert len(chunks) == 2
    assert chunks[0].text == words(120)
    assert chunks[1].text == words(21, start=101)


def test_fixed_120_words_gives_one_chunk_without_overlap_tail():
    chunks = fixed_chunks([Block(words(120), 1)])
    assert [c.text for c in chunks] == [words(120)]


def test_fixed_short_input_gives_one_chunk():
    assert [c.text for c in fixed_chunks([Block(words(5), 1)])] == [words(5)]


def test_fixed_consecutive_chunks_share_overlap():
    chunks = fixed_chunks([Block(words(350), 1)])
    for left, right in zip(chunks, chunks[1:]):
        assert left.text.split()[-20:] == right.text.split()[:20]
    assert chunks[-1].text.split()[-1] == "w350"


def test_fixed_counts_words_across_blocks_and_keeps_first_word_page():
    chunks = fixed_chunks([Block(words(110), 1), Block(words(30, start=111), 2)])
    assert chunks[0].text == words(120) and chunks[0].page == 1
    assert chunks[1].text == words(40, start=101) and chunks[1].page == 1


def test_fixed_rejects_overlap_not_smaller_than_window():
    with pytest.raises(ValueError):
        fixed_chunks([Block("a b c", 1)], window=10, overlap=10)


# --- sentence ------------------------------------------------------------

def test_sentence_keeps_punctuation_and_short_answer_together():
    text = "Reset your password from the login page. The link expires in thirty minutes."
    chunks = sentence_chunks([Block(text, 1)])
    assert [c.text for c in chunks] == [text]


@pytest.mark.parametrize(
    "text, expected",
    [
        ("We accept cards, e.g. Visa and Amex. Bank transfers work too.",
         ["We accept cards, e.g. Visa and Amex.", "Bank transfers work too."]),
        ("Ask Dr. Rivera. She can help.", ["Ask Dr. Rivera.", "She can help."]),
        ("Prices are in U.S. dollars. Taxes apply.", ["Prices are in U.S. dollars.", "Taxes apply."]),
        ("Is it ready? Yes! Ship it", ["Is it ready?", "Yes!", "Ship it"]),
        ('He said "Stop." Then he left.', ['He said "Stop."', "Then he left."]),
        ("Version 2.5 is out. Upgrade now.", ["Version 2.5 is out.", "Upgrade now."]),
        ("no punctuation at all", ["no punctuation at all"]),
        # Hebrew has no letter case; its sentences must still be split.
        ("שלום לכולם. זה משפט שני. וזה משפט שלישי.",
         ["שלום לכולם.", "זה משפט שני.", "וזה משפט שלישי."]),
        ('הוא אמר "עצור." ואז הלך.', ['הוא אמר "עצור."', "ואז הלך."]),
        ("Mixed text. שורה בעברית. Back to English.",
         ["Mixed text.", "שורה בעברית.", "Back to English."]),
        # A lowercase Latin letter does not start a sentence (known limitation).
        ("Open at approx. ten each day.", ["Open at approx. ten each day."]),
    ],
)
def test_split_sentences(text, expected):
    assert split_sentences(text) == expected


def test_sentence_groups_up_to_target_and_never_splits_a_sentence():
    s = "Start " + words(49) + "."
    chunks = sentence_chunks([Block(f"{s} {s} {s}", 1)])
    assert [len(c.text.split()) for c in chunks] == [100, 50]


def test_sentence_longer_than_target_becomes_its_own_chunk():
    long_sentence = "Start " + words(129) + "."
    chunks = sentence_chunks([Block(f"Short one. {long_sentence} Tail.", 1)])
    assert [len(c.text.split()) for c in chunks] == [2, 130, 1]


def test_sentence_page_is_page_of_first_sentence():
    chunks = sentence_chunks([Block("First page text.", 1), Block("Second page text.", 2)])
    assert chunks == [Chunk("First page text. Second page text.", 1, ((17, 2),))]


# --- pages of chunks cut from a paragraph that crosses a page break ------

# A paragraph that starts on page 1 and continues on page 2 after 130 words.
CROSSING = Block(words(130) + " " + words(100, start=131), 1, page_breaks=((len(words(130)) + 1, 2),))


def test_fixed_window_reports_the_page_its_first_word_is_on():
    chunks = fixed_chunks([CROSSING])
    assert [c.page for c in chunks] == [1, 1, 2]  # windows start at words 1, 101 and 201
    assert chunks[1].page_at(chunks[1].text.index("w131")) == 2


def test_sentence_group_reports_the_page_its_first_sentence_is_on():
    page1 = " ".join(f"Page one sentence {i}." for i in range(30))  # 120 words
    page2 = " ".join(f"Page two sentence {i}." for i in range(5))
    block = Block(f"{page1} {page2}", 1, page_breaks=((len(page1) + 1, 2),))
    chunks = sentence_chunks([block])
    assert [c.page for c in chunks] == [1, 2]
    assert chunks[1].text.startswith("Page two")


def test_character_cap_pieces_report_their_own_page():
    first, second = "x " * 500, "y " * 500  # 1,999 characters: two pieces
    chunk = Chunk(f"{first.strip()} {second.strip()}", 4, ((len(first), 5),))
    pieces = enforce_max_chars([chunk], 1500)
    assert [p.page for p in pieces] == [4, 5]
    assert pieces[0].page_breaks == ((len(first), 5),) and pieces[1].page_breaks == ()


def test_paragraph_chunk_keeps_the_page_breaks_of_its_parts():
    heading = Block("Backups", 1, heading=True)
    chunks = paragraph_chunks([heading, CROSSING])
    assert chunks[0].page == 1
    assert chunks[0].page_breaks == ((len("Backups ") + len(words(130)) + 1, 2),)



# --- sentences longer than the character cap ------------------------------

CLAUSE = "the billing team reviews the purchase date and the plan type"  # 60 chars


def long_sentence(clauses: int, sep: str = ", ") -> str:
    return "When a refund is requested " + sep.join([CLAUSE] * clauses) + "."


def test_long_sentence_is_split_at_clause_boundaries_in_production_path():
    sentence = long_sentence(40)  # about 2,500 characters, one sentence
    assert len(sentence) > MAX_CHUNK_CHARS
    chunks = chunk_blocks([Block(f"Short intro. {sentence} Short outro.", 3)], "sentence")
    texts = [c.text for c in chunks]
    assert all(0 < len(t) <= MAX_CHUNK_CHARS for t in texts)
    # Every cut falls on a clause break, and no text is lost.
    # The pieces are over 120 words, so the short sentences around them stay apart.
    assert texts[0] == "Short intro." and texts[-1] == "Short outro."
    pieces = texts[1:-1]
    assert len(pieces) == 2
    assert pieces[0].startswith("When a refund") and pieces[0].endswith(",")
    assert pieces[-1].endswith("the plan type.")
    assert " ".join(texts) == f"Short intro. {sentence} Short outro."
    assert {c.page for c in chunks} == {3}


@pytest.mark.parametrize("sep", ["; ", ": ", " — "])
def test_long_sentence_splits_at_other_clause_marks(sep):
    pieces = split_long_sentence(long_sentence(40, sep), 1500)
    assert len(pieces) > 1
    assert all(len(p) <= 1500 for p in pieces)
    assert all(p.endswith(sep.strip()) for p in pieces[:-1])


def test_long_sentence_without_clause_marks_falls_back_to_whitespace():
    sentence = long_sentence(40, sep=" and ")
    pieces = split_long_sentence(sentence, 1500)
    assert all(len(p) <= 1500 for p in pieces)
    assert " ".join(pieces) == sentence


def test_long_sentence_without_whitespace_is_cut_at_the_cap():
    assert [len(p) for p in split_long_sentence("x" * 3200, 1500)] == [1500, 1500, 200]


def test_sentence_within_cap_is_unchanged():
    assert split_long_sentence("Short sentence, with a comma.", 1500) == ["Short sentence, with a comma."]


def test_sentence_groups_respect_the_character_cap():
    # Two sentences of few but long words: under 120 words together, over 1,500 characters.
    long_words = " ".join(["internationalisation-configuration"] * 25)  # 25 words, ~875 chars
    first, second = f"First {long_words}.", f"Second {long_words}."
    chunks = chunk_blocks([Block(f"{first} {second}", 1)], "sentence")
    assert [c.text for c in chunks] == [first, second]


# --- paragraph -----------------------------------------------------------

def test_paragraph_heading_merges_into_following_paragraph():
    body = "Every invoice is stored in the Billing section of your account dashboard."
    chunks = paragraph_chunks([Block("Billing", None, heading=True), Block(body, None)])
    assert [c.text for c in chunks] == [f"Billing {body}"]


def test_paragraph_long_heading_still_merges():
    heading = "Can I get invoices with my company's VAT number and address?"
    body = "Yes, add them under Settings and they will appear on new invoices."
    chunks = paragraph_chunks([Block(heading, None, heading=True), Block(body, None)])
    assert [c.text for c in chunks] == [f"{heading} {body}"]


def test_paragraph_consecutive_headings_merge_into_first_body():
    body = "We accept major credit cards as well as bank transfers for annual plans."
    blocks = [Block("Billing FAQ", None, heading=True), Block("Payment methods", None, heading=True), Block(body, None)]
    assert [c.text for c in paragraph_chunks(blocks)] == [f"Billing FAQ Payment methods {body}"]


def test_paragraph_trailing_short_paragraph_is_kept():
    body = "Cancel any time from Settings and your data is kept for ninety days."
    chunks = paragraph_chunks([Block(body, 1), Block("Thanks!", 1)])
    assert [c.text for c in chunks] == [f"{body} Thanks!"]


def test_paragraph_one_chunk_per_paragraph_in_order():
    paras = [f"Paragraph {i} " + words(10) for i in range(3)]
    assert [c.text for c in paragraph_chunks([Block(p, 1) for p in paras])] == paras


# --- character cap -------------------------------------------------------

def test_cap_unbroken_string_splits_exactly_and_rejoins():
    text = "x" * 5000
    pieces = split_text(text, 1500)
    assert [len(p) for p in pieces] == [1500, 1500, 1500, 500]
    assert "".join(pieces) == text


def test_cap_prefers_whitespace_and_only_drops_boundary_whitespace():
    text = " ".join(["word"] * 600)  # 2999 chars
    pieces = split_text(text, 1500)
    assert all(len(p) <= 1500 for p in pieces)
    assert " ".join(pieces) == text


def test_cap_long_url_inside_paragraph():
    url = "https://example.com/" + "a" * 3000
    text = f"See {url} for details."
    pieces = split_text(text, 1500)
    assert all(0 < len(p) <= 1500 for p in pieces)
    assert pieces[0] == "See"
    assert "".join(pieces[1:-1]) + pieces[-1].split(" ")[0] == url


def test_cap_short_text_unchanged():
    assert split_text("hello world", 1500) == ["hello world"]


@pytest.mark.parametrize("strategy", ["fixed", "sentence", "paragraph"])
def test_every_strategy_respects_cap_and_order(strategy):
    long_word = "z" * 4000
    blocks = [Block("Intro paragraph with enough words to stand alone here.", 1),
              Block(f"Oversized {long_word} paragraph ends here.", 1),
              Block("Closing paragraph with enough words to stand alone too.", 2)]
    chunks = chunk_blocks(blocks, strategy)
    assert all(0 < len(c.text) <= MAX_CHUNK_CHARS for c in chunks)
    joined = " ".join(c.text for c in chunks)
    assert joined.index("Intro") < joined.index("Oversized") < joined.index("Closing")


def test_enforce_max_chars_keeps_page():
    chunks = enforce_max_chars([Chunk("y" * 3001, 7)], 1500)
    assert [c.page for c in chunks] == [7, 7, 7]


def test_unknown_strategy_rejected():
    with pytest.raises(ValueError):
        chunk_blocks([Block("text", 1)], "nonsense")


def test_cli_strategy_names_match_implemented_strategies():
    from retrieval.chunking import STRATEGIES
    from retrieval.config import STRATEGY_NAMES

    assert set(STRATEGY_NAMES) == set(STRATEGIES)
