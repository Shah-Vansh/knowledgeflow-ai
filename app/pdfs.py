"""Reading PDFs and splitting their text into chunks."""
import re
from dataclasses import dataclass
from typing import List, Tuple

import pymupdf

from app import ocr
from app.config import settings


class PDFError(ValueError):
    """A PDF we refuse or can't read. The message is safe to show the user."""


@dataclass
class PDFText:
    page_count: int
    pages: List[Tuple[int, str]]      # (page number from 1, text)
    ocr_pages: int = 0                # how many pages were read with OCR


def _needs_ocr(page, text: str) -> bool:
    """A page with (almost) no text but with a picture on it: most likely a scan."""
    return len(text) < settings.OCR_MIN_TEXT_CHARS and bool(page.get_images())


def read_pdf(path: str) -> PDFText:
    try:
        with open(path, "rb") as handle:          # read into memory: no file lock left behind on errors
            doc = pymupdf.open(stream=handle.read(), filetype="pdf")
    except Exception:
        raise PDFError("The file could not be opened as a PDF")
    with doc:
        if doc.needs_pass:
            raise PDFError("The PDF is password-protected")
        if doc.page_count > settings.MAX_PDF_PAGES:
            raise PDFError(f"The PDF has {doc.page_count} pages; the limit is {settings.MAX_PDF_PAGES}")
        pages, scanned = [], []
        for number, page in enumerate(doc, start=1):
            text = page.get_text().strip()
            if _needs_ocr(page, text):
                scanned.append((number, page, text))
            elif text:
                pages.append((number, text))

        read_with_ocr = 0
        if scanned:
            reader = ocr.get_reader()
            if reader is None:
                if not pages:
                    raise PDFError("No text was found in the PDF (it looks like a scan, and OCR is turned off)")
            elif len(scanned) > settings.OCR_MAX_PAGES:
                raise PDFError(f"The PDF has {len(scanned)} scanned pages; at most {settings.OCR_MAX_PAGES} "
                               "can be read with OCR")
            else:
                for number, page, text in scanned:
                    png = page.get_pixmap(dpi=settings.OCR_DPI).tobytes("png")
                    found = reader.read(png).strip()
                    if len(found) > len(text):
                        text, read_with_ocr = found, read_with_ocr + 1
                    if text:
                        pages.append((number, text))
                pages.sort()
        if not pages:
            raise PDFError("No text was found in the PDF")
        return PDFText(page_count=doc.page_count, pages=pages, ocr_pages=read_with_ocr)


_SENTENCE_END = re.compile(r"(?<=[.!?])\s+")


def chunk_text(text: str, size: int, overlap: int) -> List[str]:
    """
    Split into chunks of at most `size` characters, breaking at paragraph or sentence ends
    where possible. Consecutive chunks share about `overlap` characters so an idea cut at a
    boundary is still found.
    """
    text = re.sub(r"[ \t]+", " ", text).strip()
    if not text:
        return []
    pieces: List[str] = []
    for paragraph in re.split(r"\n\s*\n", text):
        paragraph = " ".join(paragraph.split())
        if len(paragraph) <= size:
            pieces.append(paragraph)
            continue
        for sentence in _SENTENCE_END.split(paragraph):
            while len(sentence) > size:                 # a very long "sentence": hard split
                pieces.append(sentence[:size])
                sentence = sentence[size:]
            if sentence:
                pieces.append(sentence)

    chunks: List[str] = []
    current = ""
    for piece in pieces:
        if current and len(current) + 1 + len(piece) > size:
            chunks.append(current)
            tail = current[-overlap:] if overlap else ""
            current = (tail[tail.find(" ") + 1:] if " " in tail else tail) if tail else ""
            if current and len(current) + 1 + len(piece) > size:
                current = ""
        current = f"{current} {piece}".strip() if current else piece
    if current:
        chunks.append(current)
    return chunks


def chunk_pages(pages: List[Tuple[int, str]]) -> List[Tuple[int, int, str]]:
    """(page, chunk_index, text) for every chunk of every page; chunk_index runs across the document."""
    chunks = []
    for page, text in pages:
        for piece in chunk_text(text, settings.CHUNK_SIZE, settings.CHUNK_OVERLAP):
            chunks.append((page, len(chunks), piece))
    return chunks
