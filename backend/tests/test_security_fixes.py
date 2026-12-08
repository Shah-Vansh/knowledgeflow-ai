"""Regression tests for the security review fixes (request limits, ingestion limits, lockout, ids)."""
import os
import tempfile
import uuid
from datetime import datetime, timedelta, timezone

import fitz
import pytest
from fastapi.testclient import TestClient

from app.core.access import _as_int
from app.core.config import settings
from app.db.models import Document, User, Workspace, WorkspaceMember
from app.db.session import SessionLocal
from app.main import app
from app.rag import multimodal
from app.rag.experiments import TEMP_PREFIX, purge_temporary_workspaces
from app.rag.multimodal import IngestReport, extract_image_elements
from app.rag.pipeline import ingest_document
from tests.auth_helpers import PASSWORD

client = TestClient(app)


@pytest.fixture
def db_session():
    session = SessionLocal()
    yield session
    session.close()


@pytest.fixture
def cleanup():
    """Workspace ids and user emails created by a test; removed afterwards."""
    created = {"workspaces": [], "emails": []}
    yield created
    db = SessionLocal()
    try:
        for workspace_id in created["workspaces"]:
            db.query(Document).filter(Document.workspace_id == workspace_id).delete(synchronize_session=False)
            db.query(WorkspaceMember).filter(WorkspaceMember.workspace_id == workspace_id).delete(synchronize_session=False)
            db.query(Workspace).filter(Workspace.id == workspace_id).delete(synchronize_session=False)
        if created["emails"]:
            db.query(User).filter(User.email.in_(created["emails"])).delete(synchronize_session=False)
        db.commit()
    finally:
        db.close()


# ------------------------------------------------------------- request body size

def test_chunked_body_over_the_limit_is_refused(monkeypatch):
    """No Content-Length (chunked transfer): the size is counted while the body streams."""
    monkeypatch.setattr(settings, "MAX_UPLOAD_MB", 1)  # limit = 2 MB

    def body():
        for _ in range(3 * 16):            # 3 MB in 64 KB pieces
            yield b"x" * 65536

    response = client.post("/query", content=body(), headers={"content-type": "application/json"})
    assert response.status_code == 413
    assert "too large" in response.json()["detail"]


def test_chunked_body_under_the_limit_still_works(monkeypatch):
    monkeypatch.setattr(settings, "MAX_UPLOAD_MB", 1)

    def body():
        yield b'{"question": ""}'

    response = client.post("/query", content=body(), headers={"content-type": "application/json"})
    assert response.status_code == 422      # reached validation: the body was read normally


# ------------------------------------------------------------- input bounds

@pytest.mark.parametrize("fields", [
    {"chunk_size": "1"},
    {"chunk_size": "100000"},
    {"chunk_size": "500", "overlap": "400"},   # more than half the chunk size
    {"overlap": "-1"},
])
def test_upload_rejects_unbounded_chunking(fields):
    response = client.post(
        "/documents/upload",
        files={"file": ("x.txt", b"hello world", "text/plain")},
        data=fields,
    )
    assert response.status_code == 422


def test_rechunk_rejects_unbounded_chunking():
    response = client.post("/documents/999999/rechunk", json={"chunk_size": 1})
    assert response.status_code == 422


def test_question_length_is_capped():
    response = client.post("/query", json={"question": "x" * 2001})
    assert response.status_code == 422
    response = client.post("/query/retrieve", json={"question": "x" * 2001})
    assert response.status_code == 422


@pytest.mark.parametrize("raw,expected", [
    ("12", 12), (" 7 ", 7), (5, 5),
    ("²", None), ("0", None), (0, None), (-3, None), ("-3", None),
    (str(2**31), None), (2**40, None), ("1e3", None), (True, None), (None, None),
])
def test_ids_are_plain_positive_ascii_integers(raw, expected):
    assert _as_int(raw) == expected


# ------------------------------------------------------------- ingestion limits

class _FakeOCR(multimodal.OCRProvider):
    name = "fake"

    def recognize(self, png: bytes):
        return multimodal.OCRResult(text="text from the image", confidence=0.9)


def test_oversized_image_is_refused_before_decoding(monkeypatch, tmp_path):
    """A small file claiming 6000x6000 pixels (36 MP) is refused from its header alone."""
    from PIL import Image

    path = tmp_path / "bomb.png"
    Image.new("1", (6000, 6000)).save(path)            # compresses to a few KB
    assert os.path.getsize(path) < 200_000

    def must_not_decode(*args, **kwargs):
        raise AssertionError("the image was decoded")

    monkeypatch.setattr(multimodal.fitz, "Pixmap", must_not_decode)
    report = IngestReport()
    assert extract_image_elements(str(path), _FakeOCR(), report) == []
    assert any("too large" in note for note in report.notes)


def test_embedded_image_size_is_checked_before_decoding(monkeypatch):
    def must_not_decode(*args, **kwargs):
        raise AssertionError("the image was decoded")

    monkeypatch.setattr(multimodal.fitz, "Pixmap", must_not_decode)
    declared = (12, 0, 60000, 60000, 8, "DeviceRGB", "", "Im1", "FlateDecode")
    assert multimodal._embedded_image_png(None, declared) is None


def _pdf(path, pages):
    doc = fitz.open()
    for number in range(pages):
        doc.new_page().insert_text((72, 72), f"Page {number + 1} says something useful about routes.")
    doc.save(path)
    doc.close()


def test_pdf_page_limit(monkeypatch, db_session, cleanup):
    monkeypatch.setattr(settings, "MAX_PDF_PAGES", 2)
    workspace = Workspace(name=f"sec-pages-{uuid.uuid4().hex[:8]}")
    db_session.add(workspace)
    db_session.commit()
    cleanup["workspaces"].append(workspace.id)

    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "long.pdf")
        _pdf(path, 3)
        document = ingest_document(db_session, path, "long.pdf", workspace_id=workspace.id)
    assert document.status == "failed"
    assert any("limit is 2" in note for note in document.ingest_report["notes"])


def test_chunk_cap_per_document(monkeypatch, db_session, cleanup):
    monkeypatch.setattr(settings, "MAX_CHUNKS_PER_DOCUMENT", 3)
    workspace = Workspace(name=f"sec-chunks-{uuid.uuid4().hex[:8]}")
    db_session.add(workspace)
    db_session.commit()
    cleanup["workspaces"].append(workspace.id)

    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "many.txt")
        with open(path, "w", encoding="utf-8") as f:
            f.write("A sentence about logistics and routes. " * 200)
        document = ingest_document(db_session, path, "many.txt", workspace_id=workspace.id, chunk_size=100)
    assert document.status == "failed"
    assert any("MAX_CHUNKS_PER_DOCUMENT" in note for note in document.ingest_report["notes"])


def test_unexpected_ingest_errors_do_not_reach_users(monkeypatch, db_session, cleanup):
    workspace = Workspace(name=f"sec-err-{uuid.uuid4().hex[:8]}")
    db_session.add(workspace)
    db_session.commit()
    cleanup["workspaces"].append(workspace.id)

    def boom(*args, **kwargs):
        raise RuntimeError("[SQL: INSERT ...] [parameters: ('confidential chunk text',)] /tmp/secret/path")

    monkeypatch.setattr("app.rag.pipeline.extract_elements", boom)
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "x.txt")
        with open(path, "w", encoding="utf-8") as f:
            f.write("hello")
        document = ingest_document(db_session, path, "x.txt", workspace_id=workspace.id)
    notes = " ".join(document.ingest_report["notes"])
    assert document.status == "failed"
    assert "RuntimeError" in notes
    assert "confidential" not in notes and "/tmp/secret" not in notes and "SQL" not in notes


# ------------------------------------------------------------- temporary workspaces

def test_reserved_workspace_prefix_is_refused():
    response = client.post("/workspaces", json={"name": "__EXP__ team"})
    assert response.status_code == 422


def test_purge_keeps_young_and_owned_temporary_workspaces(db_session, cleanup):
    old = datetime.now(timezone.utc) - timedelta(hours=3)
    young = Workspace(name=f"{TEMP_PREFIX}young-{uuid.uuid4().hex[:6]}")      # a run in progress
    owned = Workspace(name=f"{TEMP_PREFIX}owned-{uuid.uuid4().hex[:6]}", created_at=old)
    stale = Workspace(name=f"{TEMP_PREFIX}stale-{uuid.uuid4().hex[:6]}", created_at=old)
    user = User(email=f"sec-owner-{uuid.uuid4().hex[:6]}@example.com", password_hash="x")
    db_session.add_all([young, owned, stale, user])
    db_session.commit()
    cleanup["workspaces"].extend([young.id, owned.id, stale.id])
    cleanup["emails"].append(user.email)
    db_session.add(WorkspaceMember(workspace_id=owned.id, user_id=user.id, role="owner"))
    db_session.commit()
    young_id, owned_id, stale_id = young.id, owned.id, stale.id

    purge_temporary_workspaces(db_session)
    remaining = {w for (w,) in db_session.query(Workspace.id).filter(
        Workspace.id.in_([young_id, owned_id, stale_id])).all()}
    assert remaining == {young_id, owned_id}


# ------------------------------------------------------------- login lockout

def _login(email, password):
    return client.post("/auth/login", json={"email": email, "password": password})


def test_successful_logins_never_lock_an_account(monkeypatch, cleanup):
    monkeypatch.setattr(settings, "RATE_LIMIT_AUTH_PER_MINUTE", 3)
    email = f"sec-ok-{uuid.uuid4().hex[:8]}@example.com"
    cleanup["emails"].append(email)
    assert client.post("/auth/register", json={"email": email, "password": PASSWORD}).status_code == 201
    for _ in range(6):
        assert _login(email, PASSWORD).status_code == 200


def test_failures_from_one_address_do_not_lock_out_the_owner_elsewhere(monkeypatch, cleanup):
    monkeypatch.setattr(settings, "RATE_LIMIT_AUTH_PER_MINUTE", 3)
    email = f"sec-victim-{uuid.uuid4().hex[:8]}@example.com"
    cleanup["emails"].append(email)
    assert client.post("/auth/register", json={"email": email, "password": PASSWORD}).status_code == 201

    monkeypatch.setattr("app.api.auth.client_ip", lambda request: "203.0.113.9")   # the attacker
    for _ in range(3):
        assert _login(email, "wrong-password-123").status_code == 401
    assert _login(email, "wrong-password-123").status_code == 429                   # attacker is slowed

    monkeypatch.setattr("app.api.auth.client_ip", lambda request: "198.51.100.7")  # the real user
    assert _login(email, PASSWORD).status_code == 200
