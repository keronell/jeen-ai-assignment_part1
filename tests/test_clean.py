"""Unit tests for text cleaning and PDF paragraph reconstruction."""

from __future__ import annotations

from retrieval.clean import clean_paragraph, normalize_text, rebuild_pdf_paragraphs

# Raw pypdf output for docs/support-guide.pdf, page 1 (captured verbatim).
SUPPORT_GUIDE_RAW = (
    "Acme Cloud Customer Support Guide\nPassword Recovery\nIf you cannot sign in because you no "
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
    assert paragraphs[0].startswith("Acme Cloud Customer Support Guide Password Recovery If you")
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
