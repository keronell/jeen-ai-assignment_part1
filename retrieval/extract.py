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
    from pypdf.errors import PdfReadError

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
    except (PdfReadError, ValueError, KeyError, TypeError, OSError) as exc:
        raise InputFileError(f"Could not read {path.name}: the PDF appears to be corrupt.") from exc


def _extract_docx(path: Path) -> list[Block]:
    import docx
    from docx.opc.exceptions import PackageNotFoundError

    try:
        document = docx.Document(str(path))
    except (PackageNotFoundError, KeyError, ValueError, OSError) as exc:
        raise InputFileError(f"Could not read {path.name}: the DOCX appears to be corrupt.") from exc
    except Exception as exc:  # zipfile.BadZipFile, lxml errors, ...
        raise InputFileError(f"Could not read {path.name}: the DOCX appears to be corrupt.") from exc
    return list(_docx_blocks(document))


def _docx_blocks(container) -> Iterator[Block]:
    """Body paragraphs and table rows in document order.

    Each table row becomes one block, its cells joined with " | ", so a row such
    as "Refund window | 14 days" stays together. Section headers and footers are
    left out on purpose: they repeat on every page and would add noise.
    """
    from docx.table import Table

    for item in container.iter_inner_content():
        if isinstance(item, Table):
            for row in item.rows:
                cells, seen = [], set()
                for cell in row.cells:
                    if id(cell._tc) in seen:  # a merged cell is returned once per grid column
                        continue
                    seen.add(id(cell._tc))
                    text = " ".join(b.text for b in _docx_blocks(cell) if b.text)
                    if text:
                        cells.append(text)
                if cells:
                    yield Block(clean_paragraph(" | ".join(cells)), None)
        else:
            yield Block(clean_paragraph(item.text), None, heading=_is_heading_style(item))


def _is_heading_style(paragraph) -> bool:
    name = (paragraph.style.name if paragraph.style is not None else "") or ""
    return name == "Title" or name.startswith("Heading")
