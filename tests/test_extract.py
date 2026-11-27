"""Unit tests for DOCX extraction: tables, reading order, and headings."""

from __future__ import annotations

import docx
import pytest

from retrieval.extract import extract_blocks

REFUND = "Customers can get a full refund within fourteen days of a new annual plan."
CONTACT = "Contact the billing team for help with invoices and payments."


def save(document, tmp_path, name="doc.docx"):
    path = tmp_path / name
    document.save(str(path))
    return path


def test_table_only_docx_is_extracted(tmp_path):
    document = docx.Document()
    table = document.add_table(rows=2, cols=2)
    table.cell(0, 0).text, table.cell(0, 1).text = "Refunds", REFUND
    table.cell(1, 0).text, table.cell(1, 1).text = "Contact", CONTACT
    blocks = extract_blocks(save(document, tmp_path))
    assert [b.text for b in blocks] == [f"Refunds | {REFUND}", f"Contact | {CONTACT}"]
    assert all(b.page is None for b in blocks)


def test_paragraphs_and_tables_keep_document_order(tmp_path):
    document = docx.Document()
    document.add_heading("Billing FAQ", level=1)
    document.add_paragraph("Before the table.")
    table = document.add_table(rows=1, cols=2)
    table.cell(0, 0).text, table.cell(0, 1).text = "Refunds", REFUND
    document.add_paragraph("After the table.")
    blocks = extract_blocks(save(document, tmp_path))
    assert [b.text for b in blocks] == [
        "Billing FAQ", "Before the table.", f"Refunds | {REFUND}", "After the table.",
    ]
    assert [b.heading for b in blocks] == [True, False, False, False]


def test_merged_cell_is_read_once(tmp_path):
    document = docx.Document()
    table = document.add_table(rows=1, cols=3)
    merged = table.cell(0, 0).merge(table.cell(0, 1))
    merged.text = "Spans two columns"
    table.cell(0, 2).text = "Third"
    blocks = extract_blocks(save(document, tmp_path))
    assert [b.text for b in blocks] == ["Spans two columns | Third"]


def test_nested_table_text_is_kept(tmp_path):
    document = docx.Document()
    outer = document.add_table(rows=1, cols=2)
    outer.cell(0, 0).text = "Outer"
    inner = outer.cell(0, 1).add_table(rows=1, cols=1)
    inner.cell(0, 0).text = "Inner value"
    blocks = extract_blocks(save(document, tmp_path))
    assert len(blocks) == 1
    assert blocks[0].text.startswith("Outer | ")
    assert "Inner value" in blocks[0].text


def test_empty_table_rows_are_skipped(tmp_path):
    document = docx.Document()
    document.add_table(rows=2, cols=2)
    document.add_paragraph(CONTACT)
    assert [b.text for b in extract_blocks(save(document, tmp_path))] == [CONTACT]


def make_paged_pdf(path, pages):
    """A PDF whose pages carry a running header and a "Page N of M" footer."""
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    c = canvas.Canvas(str(path), pagesize=A4)
    for n, lines in enumerate(pages, start=1):
        c.drawString(72, 800, "Acme Cloud Support Guide")
        y = 740
        for line in lines:
            c.drawString(72, y, line)
            y -= 16
        c.drawString(72, 40, f"Confidential - Page {n} of {len(pages)}")
        c.showPage()
    c.save()
    return path


def test_pdf_headers_footers_removed_and_paragraph_joined_across_pages(tmp_path):
    path = make_paged_pdf(tmp_path / "paged.pdf", [
        ["Password recovery starts on the sign-in page, where the Forgot password",
         "link sends a reset email that stays"],
        ["valid for thirty minutes after it was sent to you."],
        ["Invoices are stored in the Billing section of your dashboard."],
        ["Cancelling your plan keeps the workspace available until the period ends."],
    ])
    blocks = extract_blocks(path)
    text = " ".join(b.text for b in blocks)
    assert "Acme Cloud Support Guide" not in text
    assert "Confidential" not in text and "Page 1 of 4" not in text
    # With the footer gone, the sentence that crosses the page break is one block.
    assert blocks[0].text.endswith("a reset email that stays valid for thirty minutes after it was sent to you.")
    assert blocks[0].page == 1
    assert [b.page for b in blocks] == [1, 3, 4]


def test_pdf_paragraph_spanning_three_pages_is_one_block(tmp_path):
    path = make_paged_pdf(tmp_path / "three_pages.pdf", [
        ["A refund request is reviewed by the billing team, which checks the",
         "purchase date, the plan type and"],
        ["any credits already applied to the account, and then sends a",
         "confirmation email that explains"],
        ["the amount and the expected date of the payment."],
        ["Invoices are stored in the Billing section of your dashboard."],
    ])
    blocks = extract_blocks(path)
    assert [b.page for b in blocks] == [1, 4]
    text = blocks[0].text
    assert blocks[0].page_breaks == ((text.index("any credits"), 2), (text.index("the amount"), 3))
    assert blocks[0].text.startswith("A refund request is reviewed")
    assert blocks[0].text.endswith("the expected date of the payment.")
    assert "Page 2 of 4" not in blocks[0].text


def test_pdf_join_needs_the_block_to_reach_the_previous_page(tmp_path):
    # Page 2 is empty, so page 3 does not continue page 1's unfinished line.
    path = make_paged_pdf(tmp_path / "gap.pdf", [
        ["The sign-in page links to password recovery and to the help centre and"],
        [],
        ["invoices are stored in the Billing section of your dashboard."],
    ])
    blocks = extract_blocks(path)
    assert [b.page for b in blocks] == [1, 3]


def add_table(document, rows):
    table = document.add_table(rows=len(rows), cols=len(rows[0]))
    for row, values in zip(table.rows, rows):
        for cell, value in zip(row.cells, values):
            cell.text = value
    return table


def test_header_row_labels_the_cells_of_every_other_row(tmp_path):
    document = docx.Document()
    add_table(document, [["Plan", "Cancel within", "Refund"],
                         ["Monthly", "48 hours of a renewal", "That month's charge"],
                         ["Annual", "After 14 days", "None; the plan stays active"]])
    assert [b.text for b in extract_blocks(save(document, tmp_path))] == [
        "Plan: Monthly | Cancel within: 48 hours of a renewal | Refund: That month's charge",
        "Plan: Annual | Cancel within: After 14 days | Refund: None; the plan stays active",
    ]


def test_two_column_key_value_table_keeps_its_first_row_as_data(tmp_path):
    document = docx.Document()
    add_table(document, [["Refund window", "14 days"], ["Support hours", "08:00 to 20:00"]])
    assert [b.text for b in extract_blocks(save(document, tmp_path))] == [
        "Refund window | 14 days", "Support hours | 08:00 to 20:00",
    ]


def test_bold_or_marked_first_row_of_two_columns_is_a_header(tmp_path):
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    document = docx.Document()
    bold = add_table(document, [["Setting", "Default"], ["Session timeout", "12 hours"]])
    for cell in bold.rows[0].cells:
        cell.paragraphs[0].runs[0].bold = True
    marked = add_table(document, [["Region", "Backup time"], ["Europe", "02:00 UTC"]])
    marked.rows[0]._tr.get_or_add_trPr().append(OxmlElement("w:tblHeader"))
    assert [b.text for b in extract_blocks(save(document, tmp_path))] == [
        "Setting: Session timeout | Default: 12 hours", "Region: Europe | Backup time: 02:00 UTC",
    ]


def test_header_label_follows_a_merged_cell_to_the_right_column(tmp_path):
    document = docx.Document()
    table = add_table(document, [["Plan", "Price", "Storage"], ["", "", "100 GB"]])
    merged = table.cell(1, 0).merge(table.cell(1, 1))
    merged.text = "Business, billed yearly"
    assert [b.text for b in extract_blocks(save(document, tmp_path))] == [
        "Plan: Business, billed yearly | Storage: 100 GB",
    ]


def test_row_that_starts_later_in_the_grid_keeps_its_labels_aligned(tmp_path):
    # Word can omit a row's leading cells (w:gridBefore); python-docx then returns only the cells present.
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    document = docx.Document()
    table = add_table(document, [["Plan", "Storage", "Price"], ["Starter", "10 GB", "$5"], ["", "100 GB", "$10"]])
    tr = table.rows[2]._tr
    tr.remove(tr.tc_lst[0])
    grid_before = OxmlElement("w:gridBefore")
    grid_before.set(qn("w:val"), "1")
    tr.get_or_add_trPr().insert(0, grid_before)
    assert [b.text for b in extract_blocks(save(document, tmp_path))] == [
        "Plan: Starter | Storage: 10 GB | Price: $5", "Storage: 100 GB | Price: $10",
    ]


@pytest.mark.parametrize("value", ["0", "false", "off"])
def test_repeating_header_marker_switched_off_is_not_a_header(tmp_path, value):
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    document = docx.Document()
    table = add_table(document, [["Refund window", "14 days"], ["Support hours", "08:00 to 20:00"]])
    marker = OxmlElement("w:tblHeader")
    marker.set(qn("w:val"), value)
    table.rows[0]._tr.get_or_add_trPr().append(marker)
    assert [b.text for b in extract_blocks(save(document, tmp_path))] == [
        "Refund window | 14 days", "Support hours | 08:00 to 20:00",
    ]


def make_layout_pdf(path, items, pitch=12, gap=20):
    """One page drawn line by line: (text, font size) items, None for a paragraph gap."""
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    c = canvas.Canvas(str(path), pagesize=A4)
    y = 760
    for item in items:
        if item is None:
            y -= gap - pitch
            continue
        text, size = item
        c.setFont("Helvetica-Bold" if size > 10 else "Helvetica", size)
        c.drawString(72, y, text)
        y -= pitch
    c.save()
    return path


FULL_WIDTH = "Requests are limited to six hundred per minute for each workspace, and a request over"
BODY = 10


def test_pdf_full_width_last_line_does_not_swallow_the_next_section(tmp_path):
    path = make_layout_pdf(tmp_path / "sections.pdf", [
        # The paragraph's last line is as wide as the others, so line length cannot show its end.
        (FULL_WIDTH, BODY), ("the limit receives HTTP status 429 with a Retry-After header saying when to retry.", BODY),
        None, ("Notifications", 14), None,
        ("Members choose which events they hear about from the Notifications page in their", BODY),
        ("profile, and owners always receive billing warnings.", BODY),
    ])
    blocks = extract_blocks(path)
    assert [b.text[:24] for b in blocks] == ["Requests are limited to ", "Notifications Members ch"]


def test_pdf_line_ending_a_sentence_inside_a_paragraph_does_not_split_it(tmp_path):
    path = make_layout_pdf(tmp_path / "one_paragraph.pdf", [
        ("Support is available by chat and email from eight to eight on weekdays, and urgent", BODY),
        ("issues are answered around the clock.", BODY),
        ("Include the workspace name and a short description of what you expected to happen.", BODY),
        None,
        ("Invoices are stored in the Billing section of your dashboard.", BODY),
    ])
    blocks = extract_blocks(path)
    assert len(blocks) == 2
    assert blocks[0].text.endswith("around the clock. Include the workspace name and a short "
                                   "description of what you expected to happen.")


def test_pdf_blank_lines_still_split_when_the_layout_cannot_decide(tmp_path, monkeypatch):
    # Uniform spacing gives no layout evidence; pypdf's blank line must still end the paragraph.
    from retrieval import extract

    original = extract._page_lines

    def with_blank_line(page):
        lines = original(page)
        i = lines.lines.index("second paragraph starts lower case")
        return extract._PageLines(lines.lines[:i] + [""] + lines.lines[i:],
                                  lines.ys[:i] + [None] + lines.ys[i:],
                                  lines.sizes[:i] + [None] + lines.sizes[i:])

    monkeypatch.setattr(extract, "_page_lines", with_blank_line)
    path = make_layout_pdf(tmp_path / "uniform.pdf", [
        ("first paragraph without a full stop", BODY),
        ("second paragraph starts lower case", BODY),
        ("and continues here", BODY),
    ])
    assert [b.text for b in extract_blocks(path)] == [
        "first paragraph without a full stop", "second paragraph starts lower case and continues here",
    ]


class BatchedPage:
    """Stands in for a pypdf page whose producer draws several lines in one text operation."""

    def __init__(self, fragments):
        self.fragments = fragments  # (text, baseline y)

    def extract_text(self, visitor_text):
        for text, y in self.fragments:
            visitor_text(text, [1, 0, 0, 1, 0, 0], [1, 0, 0, 1, 72, y], None, 10)
        return "".join(text for text, _ in self.fragments)


def test_lines_batched_into_one_fragment_get_no_invented_positions():
    # Six evenly spaced lines of one paragraph (pitch 12); lines 4-6 arrive as one
    # fragment that reports only the last baseline, 640, for all three.
    from retrieval import extract

    page = BatchedPage([
        ("the first line of a paragraph\n", 700), ("that keeps going on the second\n", 688),
        ("and on the third line\n", 676), ("then the fourth\nand the fifth\nand the sixth\n", 640),
        ("still the same paragraph\n", 628), ("until it ends here", 616),
    ])
    lines = extract._page_lines(page)
    assert lines.ys[:3] == [700, 688, 676] and lines.ys[3:6] == [None, None, None]
    # Without invented positions, no false 36-point gap splits the paragraph.
    assert len(extract._page_paragraphs(lines, set())) == 1
