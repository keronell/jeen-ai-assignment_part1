"""Unit tests for text cleaning and PDF paragraph reconstruction."""

from __future__ import annotations

import pytest

from retrieval.clean import (
    clean_paragraph,
    layout_breaks,
    normalize_text,
    rebuild_pdf_paragraphs,
    strip_page_furniture,
)

# Raw pypdf output for docs/support-guide.pdf, page 1 (captured verbatim).
SUPPORT_GUIDE_RAW = (
    "Acme Cloud Customer Support Guide\nSigning In and Password Recovery\nIf you cannot sign in because you no "
    "longer remember your password, open the sign-in page and\nselect the Forgot password link "
    "below the login form. Enter the email address registered to your\naccount and we will send "
    "a reset link that stays valid for thirty minutes. Follow the link, choose a\nnew password of "
    "at least twelve characters, and sign in again. If the reset email does not arrive\nwithin "
    "five minutes, check your spam folder before contacting support.\nInvoices and Billing "
    "History\nEvery invoice we issue is stored in the Billing section of your account dashboard. "
    "Open Settings,\nchoose Billing, and select Invoice history to see a list of all past "
    "statements ordered by month. Each\nstatement can be downloaded as a PDF for your accounting "
    "team. Invoices are generated on the\nfirst business day of each month and are also emailed "
    "to the billing contact on file.\nCancelling Your Subscription\nYou can end your plan at any "
    "time without calling us. Go to Settings, select Subscription, and click\nCancel plan. Your "
    "workspace remains fully available until the end of the current billing period, after\nwhich "
    "it switches to read-only mode. We keep your data for ninety days after cancellation, so "
    "you\ncan export it or reactivate the plan without losing anything.\n"
)


def test_rebuild_support_guide_gives_three_sections_with_headings():
    paragraphs = rebuild_pdf_paragraphs(SUPPORT_GUIDE_RAW)
    assert len(paragraphs) == 3
    assert paragraphs[0].startswith("Acme Cloud Customer Support Guide Signing In and Password Recovery If you")
    assert paragraphs[0].endswith("before contacting support.")
    assert paragraphs[1].startswith("Invoices and Billing History Every invoice")
    assert paragraphs[2].startswith("Cancelling Your Subscription You can end")
    assert all("\n" not in p for p in paragraphs)


def test_blank_line_always_ends_paragraph():
    assert rebuild_pdf_paragraphs("first part\n\nsecond part") == ["first part", "second part"]


def test_full_width_line_ending_with_period_does_not_split():
    long_line = "This line fills the whole width of the page and ends a sentence here."
    text = f"{long_line}\nThe paragraph continues here."
    assert rebuild_pdf_paragraphs(text) == [f"{long_line} The paragraph continues here."]


def test_short_line_ending_with_period_ends_paragraph():
    long_line = "This line fills the whole width of the page and keeps on going for a while"
    text = f"{long_line}\nand then the paragraph ends.\nNext paragraph starts here."
    assert rebuild_pdf_paragraphs(text) == [
        f"{long_line} and then the paragraph ends.",
        "Next paragraph starts here.",
    ]


def test_short_hebrew_line_ending_with_period_ends_paragraph():
    long_line = "שורה ארוכה מאוד של טקסט שממלאת את כל רוחב העמוד וממשיכה עוד ועוד"
    text = f"{long_line}\nוכאן הפסקה מסתיימת.\nפסקה חדשה מתחילה כאן."
    assert rebuild_pdf_paragraphs(text) == [
        f"{long_line} וכאן הפסקה מסתיימת.",
        "פסקה חדשה מתחילה כאן.",
    ]


def test_hyphenated_word_is_rejoined():
    assert rebuild_pdf_paragraphs("automatic recov-\nery of accounts") == ["automatic recovery of accounts"]


def test_hyphen_before_capital_is_kept_as_space_join():
    assert rebuild_pdf_paragraphs("see section-\nB for details") == ["see section- B for details"]


def test_nfkc_expands_ligatures():
    assert normalize_text("ﬁle ﬂow") == "file flow"


def test_nul_and_control_characters_removed():
    assert normalize_text("pass\x00word\x07 reset") == "password reset"


def test_whitespace_collapsed_but_newlines_kept():
    assert normalize_text("  a \t b  c \r\n d  ") == "a b c\nd"


def test_clean_paragraph_single_line():
    assert clean_paragraph(" one\ntwo   three ") == "one two three"


def test_empty_text():
    assert rebuild_pdf_paragraphs("   \n  ") == []


# --- page furniture (headers, footers, page numbers) ----------------------


def page(n, body, total=4):
    return f"Acme Cloud Support Guide\n{body}\nConfidential · Page {n} of {total}"


BODIES = [
    "Reset your password from the sign-in page.",
    "Invoices are stored in the Billing section.",
    "Cancel your plan under Settings.",
    "Refunds take five to ten business days.",
]


def test_running_header_and_footer_are_removed():
    pages = [page(n, body) for n, body in enumerate(BODIES, start=1)]
    assert strip_page_furniture(pages) == BODIES


def test_identical_edge_lines_on_most_pages_count_as_furniture():
    # Ignoring digits, "Section 1 notes" ... "Section 4 notes" are one repeated line.
    pages = [f"Section {n} notes\n{body}" for n, body in enumerate(BODIES, start=1)]
    assert strip_page_furniture(pages) == BODIES


@pytest.mark.parametrize("number", ["3", "Page 3", "page 3 of 10", "- 3 -", "3 / 10", "p. 3", "עמוד 3 מתוך 10"])
def test_bare_page_number_is_removed_even_on_a_single_page(number):
    assert strip_page_furniture([f"Title\nBody text here.\n{number}"]) == ["Title\nBody text here."]


def test_repeated_lines_are_kept_in_short_documents():
    # With fewer than 3 pages a repeated first line may be real content.
    assert strip_page_furniture(["Intro\nOne.", "Intro\nTwo."]) == ["Intro\nOne.", "Intro\nTwo."]


def test_repeated_text_in_the_middle_of_a_page_is_kept():
    pages = [f"Head {n}\nA\nB\nSame middle line\nC\nD\nFoot" for n in range(4)]
    assert all("Same middle line" in text for text in strip_page_furniture(pages))


def test_numbers_inside_body_lines_are_kept():
    bodies = ["We keep data for 90 days.", "Plans start at 10 dollars.", "Support answers within 2 hours."]
    pages = [f"Header\n{body}\n{n}" for n, body in enumerate(bodies, start=1)]
    assert strip_page_furniture(pages) == bodies


# --- paragraph breaks from the page layout --------------------------------

def test_wide_gap_is_a_paragraph_break_and_line_pitch_is_not():
    # Line pitch 12; the 20-point gap after the third line separates paragraphs.
    assert layout_breaks([700, 688, 676, 656, 644]) == [False, False, True, False, None]


def test_heading_in_larger_font_stays_with_its_text():
    ys = [700, 680, 668, 656, 636, 624]
    sizes = [14, 10, 10, 10, 10, 10]
    assert layout_breaks(ys, sizes) == [False, False, False, True, False, None]


def test_upward_gap_and_missing_position_are_left_undecided():
    # A jump back up (new column, leftover footer) and an unknown position.
    assert layout_breaks([700, 688, 676, 656, 760, 748, None, 724]) == [
        False, False, True, None, False, None, None, None,
    ]


def test_page_without_layout_evidence_is_left_to_heuristics():
    assert layout_breaks([700, 688, 676, 664]) == [None] * 4  # no paragraph gap (indented paragraphs)
    assert layout_breaks([700, 680, 650]) == [None] * 3  # no gap repeats, so no line pitch
    assert layout_breaks([]) == []


def test_layout_decisions_override_the_text_heuristics():
    short_end = "This line fills the whole width of the page and keeps on going for a while"
    text = "\n".join([short_end, "ends here.", "Still the same paragraph.", "A new one that fills the whole width too."])
    # Heuristics alone split after every short line that ends a sentence.
    assert len(rebuild_pdf_paragraphs(text)) == 3
    # Layout says: ordinary line gaps after the first two, a paragraph gap after the third.
    assert rebuild_pdf_paragraphs(text, [False, False, True, None]) == [
        f"{short_end} ends here. Still the same paragraph.",
        "A new one that fills the whole width too.",
    ]


def test_undecided_lines_fall_back_to_heuristics_and_bad_length_is_ignored():
    text = "\n".join(["first part", "", "second part"])
    assert rebuild_pdf_paragraphs(text, [None, None, None]) == ["first part", "second part"]
    assert rebuild_pdf_paragraphs(text, [False]) == ["first part", "second part"]
