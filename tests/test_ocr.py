"""Scanned PDFs: pages that are only a picture are read with OCR."""
import pymupdf
import pytest

from app import keyword_index, ocr
from app.config import settings
from app.pdfs import PDFError, read_pdf
from tests.conftest import register


def scanned_pdf(pages, text_pages=()) -> bytes:
    """A PDF whose pages are pictures of text (no text layer), plus optional normal text pages at the end."""
    doc = pymupdf.open()
    for text in pages:
        source = pymupdf.open()
        page = source.new_page()
        page.insert_textbox(pymupdf.Rect(50, 50, 550, 800), text, fontsize=14)
        picture = page.get_pixmap(dpi=150)
        scan = doc.new_page(width=page.rect.width, height=page.rect.height)
        scan.insert_image(scan.rect, pixmap=picture)
        source.close()
    for text in text_pages:
        doc.new_page().insert_textbox(pymupdf.Rect(50, 50, 550, 800), text, fontsize=11)
    data = doc.tobytes()
    doc.close()
    return data


class FakeReader:
    """Returns the next prepared text for each page it is asked to read."""

    def __init__(self, *texts):
        self.texts = list(texts)
        self.calls = 0

    def read(self, png: bytes) -> str:
        assert png.startswith(b"\x89PNG")
        self.calls += 1
        return self.texts.pop(0)


def upload_bytes(client, headers, data, filename="scan.pdf"):
    return client.post("/api/documents", headers=headers, files={"file": (filename, data, "application/pdf")})


def test_a_scanned_page_is_read_with_ocr_and_can_be_searched(client):
    headers = register(client)
    reader = FakeReader("The Green Valley Library opens at 9 am on weekdays.")
    ocr.set_reader(reader)

    response = upload_bytes(client, headers, scanned_pdf(["(picture)"]))

    assert response.status_code == 201, response.text
    assert response.json()["ocr_pages"] == 1
    assert response.json()["chunk_count"] == 1
    hits = keyword_index.search(1, "When does the library open?", 5)
    assert hits and "9 am" in hits[0]["text"]


def test_only_pages_without_text_are_sent_to_ocr(client, tmp_path):
    reader = FakeReader("Scanned page about the boiler.")
    ocr.set_reader(reader)
    path = tmp_path / "mixed.pdf"
    path.write_bytes(scanned_pdf(["(picture)"], text_pages=["A normal page about the heating system."]))

    pdf = read_pdf(str(path))

    assert reader.calls == 1
    assert pdf.ocr_pages == 1
    assert pdf.pages == [(1, "Scanned page about the boiler."), (2, "A normal page about the heating system.")]


def test_a_blank_page_without_a_picture_is_not_sent_to_ocr(client, tmp_path):
    reader = FakeReader()
    ocr.set_reader(reader)
    doc = pymupdf.open()
    doc.new_page()
    doc.new_page().insert_text((50, 80), "Some real text on the second page.")
    path = tmp_path / "blank.pdf"
    doc.save(str(path))

    pdf = read_pdf(str(path))

    assert reader.calls == 0
    assert pdf.pages == [(2, "Some real text on the second page.")]


def test_a_scan_is_refused_when_ocr_is_off(client):
    headers = register(client)
    ocr.set_reader(None)

    response = upload_bytes(client, headers, scanned_pdf(["(picture)"]))

    assert response.status_code == 422
    assert "OCR is turned off" in response.json()["detail"]


def test_a_scan_with_too_many_pages_is_refused(client, monkeypatch):
    headers = register(client)
    reader = FakeReader("a", "b", "c")
    ocr.set_reader(reader)
    monkeypatch.setattr(settings, "OCR_MAX_PAGES", 2)

    response = upload_bytes(client, headers, scanned_pdf(["one", "two", "three"]))

    assert response.status_code == 422
    assert "3 scanned pages" in response.json()["detail"]
    assert reader.calls == 0


def test_a_scan_where_ocr_finds_nothing_is_refused(client):
    headers = register(client)
    ocr.set_reader(FakeReader(""))

    response = upload_bytes(client, headers, scanned_pdf(["(picture)"]))

    assert response.status_code == 422
    assert response.json()["detail"] == "No text was found in the PDF"


def test_the_real_ocr_engine_reads_a_scanned_page(tmp_path):
    pytest.importorskip("rapidocr_onnxruntime")
    ocr.set_reader(ocr.RapidOCRReader())
    path = tmp_path / "real-scan.pdf"
    path.write_bytes(scanned_pdf(["Error code E-203 means the water filter is blocked."]))
    try:
        pdf = read_pdf(str(path))
    finally:
        ocr.set_reader(None)

    assert pdf.ocr_pages == 1
    assert "E-203" in pdf.pages[0][1]
    assert "filter is blocked" in pdf.pages[0][1]


def test_ocr_that_fails_to_load_turns_itself_off(monkeypatch):
    def broken():
        raise RuntimeError("no model")

    monkeypatch.setattr(ocr, "RapidOCRReader", broken)
    monkeypatch.setattr(ocr, "_loaded", False)
    monkeypatch.setattr(settings, "OCR_ENABLED", True)
    try:
        assert ocr.get_reader() is None
    finally:
        ocr.set_reader(None)
