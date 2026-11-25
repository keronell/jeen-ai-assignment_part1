"""Unit tests for DOCX extraction: tables, reading order, and headings."""

from __future__ import annotations

import docx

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
