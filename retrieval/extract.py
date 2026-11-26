"""Extract ordered, cleaned paragraphs from PDF and DOCX files."""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator

from retrieval.clean import (
    clean_paragraph,
    ends_paragraph,
    furniture_lines,
    layout_breaks,
    normalize_text,
    rebuild_pdf_paragraphs,
)
from retrieval.errors import InputFileError, NoTextError

SUPPORTED_EXTENSIONS = {".pdf", ".docx"}

# pypdf logs parser warnings ("EOF marker not found") straight to stderr; the
# CLI reports a single clear error instead.
logging.getLogger("pypdf").setLevel(logging.ERROR)


@dataclass(frozen=True)
class Block:
    """One paragraph of source text.

    ``page`` is the 1-based PDF page the text starts on, and None for DOCX.
    ``page_breaks`` lists ``(offset, page)`` for each later page a PDF paragraph
    continues onto: the character offset in ``text`` where that page's text
    starts. ``heading`` is True when the source marks the paragraph as a title
    or heading (DOCX styles); PDF headings are already joined to their section
    by paragraph rebuilding.
    """

    text: str
    page: int | None
    heading: bool = False
    page_breaks: tuple[tuple[int, int], ...] = ()

    def page_at(self, offset: int) -> int | None:
        """Page of the character at ``offset`` in ``text``."""
        return page_at(self.page, self.page_breaks, offset)


def page_at(page: int | None, page_breaks: tuple[tuple[int, int], ...], offset: int) -> int | None:
    """Page of the character at ``offset``, given the start page and the later pages' offsets."""
    for start, later_page in page_breaks:
        if start > offset:
            break
        page = later_page
    return page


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
        pages = [_page_lines(page) for page in reader.pages]
        drops = furniture_lines([page.lines for page in pages])
        blocks: list[Block] = []
        # Page the last block ends on. A joined block keeps its start page in
        # Block.page, so the end page is tracked here for paragraphs that run
        # across several pages.
        last_end_page = 0
        for page_no, (page, drop) in enumerate(zip(pages, drops), start=1):
            first_on_page = True
            for para in _page_paragraphs(page, drop):
                para = clean_paragraph(para)
                if not para:
                    continue
                # A paragraph that continues across a page break: the previous
                # page's last block did not end a sentence.
                if first_on_page and blocks and last_end_page == page_no - 1 \
                        and not ends_paragraph(blocks[-1].text):
                    prev = blocks.pop()
                    breaks = (*prev.page_breaks, (len(prev.text) + 1, page_no))
                    blocks.append(Block(f"{prev.text} {para}", prev.page, page_breaks=breaks))
                else:
                    blocks.append(Block(para, page_no))
                first_on_page = False
                last_end_page = page_no
        return blocks
    except InputFileError:
        raise
    except Exception as exc:  # PdfReadError, IndexError, AttributeError, ... from a malformed file
        raise InputFileError(f"Could not read {path.name}: the PDF appears to be corrupt.") from exc


@dataclass(frozen=True)
class _PageLines:
    """One PDF page as normalized text lines, with each line's baseline and font size.

    ``ys`` and ``sizes`` are None when the layout could not be matched to the
    text; entries are None for blank lines.
    """

    lines: list[str]
    ys: list[float | None] | None
    sizes: list[float | None] | None


def _page_lines(page) -> _PageLines:
    """Extract a page's text and record where each line sits on the page."""
    fragments: list[tuple[str, float, float]] = []

    def visit(text, cm, tm, font_dict, font_size):
        a, b, c, d, e, f = _multiply(tm, cm)  # text space -> page space
        fragments.append((text, f, (font_size or 0) * math.hypot(c, d)))

    text = page.extract_text(visitor_text=visit) or ""
    raw_lines = text.split("\n")
    lines = [normalize_text(line) for line in raw_lines]
    if "".join(t for t, _, _ in fragments) != text or any("\n" in line for line in lines):
        return _PageLines(lines, None, None)  # layout cannot be matched to the lines
    ys: list[float | None] = [None] * len(raw_lines)
    sizes: list[float | None] = [None] * len(raw_lines)
    # A fragment reports one position. When it holds text for several lines
    # (some PDFs draw many lines in one text operation), the lines' own
    # baselines are unknown, so they stay unknown rather than share one value.
    unknown: set[int] = set()
    line_no = 0
    for fragment, y, size in fragments:
        filled = []
        for k, piece in enumerate(fragment.split("\n")):
            if k:
                line_no += 1
            if piece.strip():
                filled.append(line_no)
        if len(filled) > 1:
            unknown.update(filled)
        elif filled and ys[filled[0]] is None:  # a line sits where its first text is
            ys[filled[0]], sizes[filled[0]] = y, size or None
    for i in unknown:
        ys[i] = sizes[i] = None
    return _PageLines(lines, ys, sizes)


def _page_paragraphs(page: _PageLines, drop: set[int]) -> list[str]:
    """Paragraphs of one page after removing the lines in ``drop`` (headers, footers)."""
    keep = [i for i in range(len(page.lines)) if i not in drop]
    if page.ys is None:
        return rebuild_pdf_paragraphs("\n".join(page.lines[i] for i in keep))
    # The gaps decide between non-blank lines; where they cannot, a blank line
    # in pypdf's output still ends the paragraph, as it does without layout.
    filled = [i for i in keep if page.lines[i]]
    breaks = layout_breaks([page.ys[i] for i in filled], [page.sizes[i] for i in filled])
    for k in range(len(filled) - 1):
        if breaks[k] is None and any(not page.lines[i] for i in keep if filled[k] < i < filled[k + 1]):
            breaks[k] = True
    return rebuild_pdf_paragraphs("\n".join(page.lines[i] for i in filled), breaks)


def _multiply(m, n) -> tuple[float, float, float, float, float, float]:
    """Product of two PDF transformation matrices (a, b, c, d, e, f)."""
    a, b, c, d, e, f = m
    A, B, C, D, E, F = n
    return (a * A + b * C, a * B + b * D, c * A + d * C, c * B + d * D, e * A + f * C + E, e * B + f * D + F)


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
