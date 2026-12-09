"""Upload PDFs (only PDFs), then list, view and delete them."""
import hashlib
import logging
import os
import re
import tempfile
from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app import keyword_index, vectorstore
from app.config import settings
from app.db import iso, Document, User, get_db
from app.pdfs import PDFError, chunk_pages, read_pdf
from app.security import current_user

router = APIRouter(prefix="/api/documents", tags=["documents"])
logger = logging.getLogger(__name__)


def user_upload_dir(user_id: int) -> Path:
    return settings.DATA_DIR / "uploads" / str(int(user_id))


def _stored_path(document: Document) -> Path:
    return user_upload_dir(document.user_id) / f"{int(document.id)}.pdf"


def _clean_filename(name: str) -> str:
    name = os.path.basename((name or "").replace("\\", "/"))
    name = re.sub(r"[^\w.\- ()]+", "_", name).strip(" .") or "document.pdf"
    return name[:200]


def _document_out(document: Document) -> dict:
    return {"id": document.id, "filename": document.filename, "size_bytes": document.size_bytes,
            "page_count": document.page_count, "chunk_count": document.chunk_count,
            "created_at": iso(document.created_at)}


def _owned(db: Session, user: User, document_id: int) -> Document:
    document = db.get(Document, document_id)
    if document is None or document.user_id != user.id:
        raise HTTPException(status_code=404, detail="Document not found")   # same answer for "not yours"
    return document


def _save_upload(upload: UploadFile) -> tuple:
    """Streams the upload to a temporary file, enforcing the size limit. Returns (path, size, sha256)."""
    limit = settings.MAX_UPLOAD_MB * 1024 * 1024
    digest, size = hashlib.sha256(), 0
    temp_dir = settings.DATA_DIR / "uploads" / "tmp"       # same drive as the final folder, so the move works
    temp_dir.mkdir(parents=True, exist_ok=True)
    handle, path = tempfile.mkstemp(suffix=".pdf", dir=temp_dir)
    try:
        with os.fdopen(handle, "wb") as out:
            first = True
            while chunk := upload.file.read(1024 * 1024):
                if first and not chunk.startswith(b"%PDF-"):
                    raise HTTPException(status_code=415, detail="Only PDF files are accepted")
                first = False
                size += len(chunk)
                if size > limit:
                    raise HTTPException(status_code=413, detail=f"The file is larger than {settings.MAX_UPLOAD_MB} MB")
                digest.update(chunk)
                out.write(chunk)
        if size == 0:
            raise HTTPException(status_code=422, detail="The file is empty")
        return path, size, digest.hexdigest()
    except BaseException:
        os.unlink(path)
        raise


@router.post("", status_code=201)
def upload_pdf(file: UploadFile = File(...), user: User = Depends(current_user), db: Session = Depends(get_db)):
    filename = _clean_filename(file.filename)
    if not filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=415, detail="Only PDF files are accepted")
    temp_path, size, sha256 = _save_upload(file)
    try:
        if db.query(Document.id).filter(Document.user_id == user.id, Document.sha256 == sha256).first():
            raise HTTPException(status_code=409, detail="You have already uploaded this PDF")
        try:
            pdf = read_pdf(temp_path)
        except PDFError as exc:
            raise HTTPException(status_code=422, detail=str(exc))
        chunks = chunk_pages(pdf.pages)

        document = Document(user_id=user.id, filename=filename, sha256=sha256, size_bytes=size,
                            page_count=pdf.page_count, chunk_count=len(chunks))
        db.add(document)
        db.flush()                                    # gives the document its id
        try:
            vectorstore.add_chunks(user.id, document.id, filename, chunks)
            keyword_index.add_chunks(user.id, document.id, filename, chunks)
            target = _stored_path(document)
            target.parent.mkdir(parents=True, exist_ok=True)
            os.replace(temp_path, target)
            db.commit()
            if pdf.ocr_pages:
                logger.info("Read %d scanned page(s) of document %d with OCR", pdf.ocr_pages, document.id)
        except Exception:
            db.rollback()
            vectorstore.delete_document(document.id)
            keyword_index.delete_document(document.id)
            logger.exception("Storing PDF failed")
            raise HTTPException(status_code=500, detail="The PDF could not be stored. Details are in the server log.")
        return {**_document_out(document), "ocr_pages": pdf.ocr_pages}
    finally:
        if os.path.exists(temp_path):
            os.unlink(temp_path)


@router.get("")
def list_documents(user: User = Depends(current_user), db: Session = Depends(get_db)):
    rows = db.query(Document).filter(Document.user_id == user.id).order_by(Document.id.desc()).all()
    return [_document_out(d) for d in rows]


@router.get("/{document_id}")
def get_document(document_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return _document_out(_owned(db, user, document_id))


@router.get("/{document_id}/file")
def view_document(document_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    document = _owned(db, user, document_id)
    path = _stored_path(document)
    if not path.exists():
        raise HTTPException(status_code=404, detail="The PDF file is missing on the server")
    return FileResponse(path, media_type="application/pdf", filename=document.filename,
                        content_disposition_type="inline")


@router.delete("/{document_id}", status_code=204)
def delete_document(document_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    document = _owned(db, user, document_id)
    vectorstore.delete_document(document.id)
    keyword_index.delete_document(document.id)
    _stored_path(document).unlink(missing_ok=True)
    db.delete(document)
    db.commit()
