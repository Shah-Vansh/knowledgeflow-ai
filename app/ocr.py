"""Reading text from scanned PDF pages (pages that are only an image) with RapidOCR, on this machine."""
import logging
import threading
from typing import Optional, Protocol

from app.config import settings

log = logging.getLogger(__name__)


class PageReader(Protocol):
    def read(self, png: bytes) -> str: ...


class RapidOCRReader:
    """RapidOCR: ONNX text detection and recognition models that ship with the package."""

    def __init__(self):
        from rapidocr_onnxruntime import RapidOCR
        self._engine = RapidOCR()
        self._lock = threading.Lock()          # one page at a time: the engine isn't thread-safe

    def read(self, png: bytes) -> str:
        with self._lock:
            result, _ = self._engine(png)
        if not result:
            return ""
        lines = sorted(result, key=lambda box: (round(box[0][0][1] / 10), box[0][0][0]))   # top to bottom, left to right
        return "\n".join(text for _, text, score in lines if text.strip() and float(score) >= settings.OCR_MIN_CONFIDENCE)


_reader: Optional[PageReader] = None
_loaded = False
_load_lock = threading.Lock()


def set_reader(reader: Optional[PageReader]) -> None:
    """Replace the OCR engine (tests use a fake one, None turns OCR off)."""
    global _reader, _loaded
    _reader, _loaded = reader, True


def get_reader() -> Optional[PageReader]:
    """The OCR engine, loaded on first use; None if OCR is off or can't load."""
    global _reader, _loaded
    if _loaded:
        return _reader
    with _load_lock:
        if not _loaded:
            if settings.OCR_ENABLED:
                try:
                    _reader = RapidOCRReader()
                except Exception:
                    log.exception("OCR could not be loaded; scanned PDFs will be refused")
                    _reader = None
            _loaded = True
    return _reader
