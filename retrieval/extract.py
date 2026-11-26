"""Extract ordered, cleaned paragraphs from PDF and DOCX files."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator

from retrieval.clean import clean_paragraph, ends_paragraph, rebuild_pdf_paragraphs, strip_page_furniture
from retrieval.errors import InputFileError, NoTextError

SUPPORTED_EXTENSIONS = {".pdf", ".docx"}

# pypdf logs parser warnings ("EOF marker not found") straight to stderr; the
# CLI reports a single clear error instead.
logging.getLogger("pypdf").setLevel(logging.ERROR)


@dataclass(frozen=True)
class Block:
    """One paragraph of source text.

    ``page`` is 1-based for PDFs and None for DOCX. ``heading`` is True when the
    source marks the paragraph as a title or heading (DOCX styles); PDF headings
    are already joined to their section by paragraph rebuilding.
    """

    text: str
    page: int | None
    heading: bool = False


def validate_input_path(path: Path) -> None:
    """Check that ``path`` is an existing .pdf or .docx file; raise InputFileError if not."""
    if not path.exists():
        raise InputFileError(f"File not found: {path.name}")
    if not path.is_file():
        raise InputFileError(f"Not a file: {path.name}")
    if path.suffix.lower() not in SUPPORTED_EXTENSIONS:
        raise InputFileError(
            f"Unsupported file type '{path.suffix or '(none)'}'. Supported types: .pdf, .docx"
        )


def extract_blocks(path: Path) -> list[Block]:
    """Return the document's paragraphs in reading order.

    Raises InputFileError for unreadable files and NoTextError when the document
    contains no extractable text (for example a scanned, image-only PDF).
    """
    validate_input_path(path)
    if path.suffix.lower() == ".pdf":
        blocks = _extract_pdf(path)
    else:
        blocks = _extract_docx(path)
    blocks = [b for b in blocks if b.text]
    if not blocks:
        hint = " It may be a scanned or image-only document." if path.suffix.lower() == ".pdf" else ""
        raise NoTextError(f"No extractable text found in {path.name}.{hint}")
    return blocks


def _extract_pdf(path: Path) -> list[Block]:
    from pypdf import PdfReader

    try:
        reader = PdfReader(path)
        if reader.is_encrypted:
            try:
                ok = reader.decrypt("")
            except Exception as exc:  # missing crypto backend or bad encryption
                raise InputFileError(f"{path.name} is encrypted and cannot be read.") from exc
            if not ok:
                raise InputFileError(f"{path.name} is password-protected and cannot be read.")
        page_texts = strip_page_furniture([page.extract_text() or "" for page in reader.pages])
        blocks: list[Block] = []
        # Page the last block ends on. A joined block keeps its start page in
        # Block.page, so the end page is tracked here for paragraphs that run
        # across several pages.
        last_end_page = 0
        for page_no, text in enumerate(page_texts, start=1):
            first_on_page = True
            for para in rebuild_pdf_paragraphs(text):
                para = clean_paragraph(para)
                if not para:
                    continue
                # A paragraph that continues across a page break: the previous
                # page's last block did not end a sentence.
                if first_on_page and blocks and last_end_page == page_no - 1 \
                        and not ends_paragraph(blocks[-1].text):
                    prev = blocks.pop()
                    blocks.append(Block(f"{prev.text} {para}", prev.page))
                else:
                    blocks.append(Block(para, page_no))
                first_on_page = False
                last_end_page = page_no
        return blocks
    except InputFileError:
        raise
    except Exception as exc:  # PdfReadError, IndexError, AttributeError, ... from a malformed file
        raise InputFileError(f"Could not read {path.name}: the PDF appears to be corrupt.") from exc


def _extract_docx(path: Path) -> list[Block]:
    import docx

    # Opening and walking the body both stay inside the try: a malformed file can
    # open fine and fail only while its content is read.
    try:
        return list(_docx_blocks(docx.Document(str(path))))
    except Exception as exc:  # BadZipFile, lxml errors, IndexError, ... from a malformed file
        raise InputFileError(f"Could not read {path.name}: the DOCX appears to be corrupt.") from exc


def _docx_blocks(container) -> Iterator[Block]:
    """Body paragraphs and table rows in document order.

    Each table row becomes one block, its cells joined with " | ", so a row such
    as "Refund window | 14 days" stays together. When the first row is a header
    row (see ``_is_header_row``), it is not a block of its own; instead every
    other row labels its cells with it ("Plan: Annual | Refund: None"), so a
    row still says what its values mean when it is retrieved alone. Section
    headers and footers are left out on purpose: they repeat on every page and
    would add noise.
    """
    from docx.table import Table

    for item in container.iter_inner_content():
        if isinstance(item, Table):
            rows = [_row_cells(row) for row in item.rows]
            header_by_column: dict[int, str] = {}
            if len(rows) >= 2 and _is_header_row(item.rows[0], rows[0]):
                header_by_column = dict(rows[0])
                rows = rows[1:]
            for cells in rows:
                parts = [
                    f"{header_by_column[col]}: {text}" if header_by_column.get(col) else text
                    for col, text in cells
                    if text
                ]
                if parts:
                    yield Block(clean_paragraph(" | ".join(parts)), None)
        else:
            yield Block(clean_paragraph(item.text), None, heading=_is_heading_style(item))


def _row_cells(row) -> list[tuple[int, str]]:
    """(grid column, text) for each distinct cell of a table row.

    A row can start later in the grid (``w:gridBefore``); ``row.cells`` holds
    only the cells present, so counting starts at the row's first grid column.
    """
    cells, seen = [], set()
    for col, cell in enumerate(row.cells, start=row.grid_cols_before):
        if id(cell._tc) in seen:  # a merged cell is returned once per grid column
            continue
        seen.add(id(cell._tc))
        cells.append((col, clean_paragraph(" ".join(b.text for b in _docx_blocks(cell) if b.text))))
    return cells


# A first-row cell longer than this, or ending a sentence, is data, not a column label.
HEADER_CELL_MAX_WORDS = 4
# OOXML on/off values that switch a property off (ST_OnOff); no w:val means on.
_OFF_VALUES = {"0", "false", "off"}


def _is_header_row(row, cells: list[tuple[int, str]]) -> bool:
    """True if a table's first row labels its columns.

    Either Word marks it as a repeating header row (a ``w:tblHeader`` that is
    not switched off with a false ``w:val``), or every cell is a short
    label (filled, at most HEADER_CELL_MAX_WORDS words, without sentence
    punctuation) and the row looks like a header: the table has three or more
    columns, or the row is bold. A two-column key/value table ("Refund window |
    14 days") has short first-row cells too, so two plain columns are not
    enough; its first row stays data.
    """
    from docx.oxml.ns import qn

    tr_pr = row._tr.trPr
    marker = tr_pr.find(qn("w:tblHeader")) if tr_pr is not None else None
    if marker is not None and (marker.get(qn("w:val")) or "true").lower() not in _OFF_VALUES:
        return True
    labels = bool(cells) and all(
        text and len(text.split()) <= HEADER_CELL_MAX_WORDS and not ends_paragraph(text)
        for _, text in cells
    )
    return labels and (len(cells) >= 3 or _is_bold_row(row))


def _is_bold_row(row) -> bool:
    runs = [run for cell in row.cells for p in cell.paragraphs for run in p.runs if run.text.strip()]
    return bool(runs) and all(run.bold for run in runs)


def _is_heading_style(paragraph) -> bool:
    name = (paragraph.style.name if paragraph.style is not None else "") or ""
    return name == "Title" or name.startswith("Heading")
