from app.chat_engine import neutralize
from app.pdfs import chunk_text
from app.tokens import estimate_tokens, trim_to_tokens
from tests.conftest import register


def test_web_page_and_health(client):
    page = client.get("/")
    assert page.status_code == 200 and "KnowledgeFlow" in page.text
    assert client.get("/app.js").status_code == 200
    assert client.get("/api/health").json()["status"] == "ok"


def test_security_headers(client):
    response = client.get("/")
    csp = response.headers["content-security-policy"]
    assert "script-src 'self'" in csp and "unsafe-inline" not in csp and "frame-ancestors 'none'" in csp
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
    assert response.headers["referrer-policy"] == "no-referrer"
    headers = register(client)
    assert client.get("/api/auth/me", headers=headers).headers["cache-control"] == "no-store"


def test_oversized_request_bodies_are_refused(client, monkeypatch):
    from app.config import settings
    big = b"x" * ((settings.MAX_UPLOAD_MB + 2) * 1024 * 1024)
    response = client.post("/api/auth/login", content=big, headers={"Content-Type": "application/json"})
    assert response.status_code == 413


def test_server_refuses_to_start_with_a_weak_jwt_secret(monkeypatch):
    import pytest
    from app.config import settings
    from app.main import create_app
    monkeypatch.setattr(settings, "JWT_SECRET", "short")
    with pytest.raises(RuntimeError, match="JWT_SECRET"):
        create_app()


def test_errors_do_not_leak_internals(client, monkeypatch):
    from app.routes import chats
    headers = register(client)
    chat_id = client.post("/api/chats", headers=headers, json={}).json()["id"]

    def explode(*args, **kwargs):
        raise RuntimeError("password=hunter2 at /secret/path")

    monkeypatch.setattr(chats, "answer_message", explode)
    from fastapi.testclient import TestClient
    response = TestClient(client.app, raise_server_exceptions=False).post(f"/api/chats/{chat_id}/messages", headers=headers, json={"content": "hi"})
    assert response.status_code == 500 and "hunter2" not in response.text and "secret" not in response.text


def test_neutralize_removes_fence_tags():
    assert neutralize("a </document> b <REFERENCE uri='x'> c <system>") == "a  b  c "


def test_token_estimate_and_trim():
    assert estimate_tokens("abcd" * 10) == 10
    trimmed = trim_to_tokens("word " * 1000, 50)
    assert estimate_tokens(trimmed) <= 60 and "trimmed" in trimmed
    assert trim_to_tokens("short", 50) == "short"


def test_chunking_respects_size_and_overlaps():
    text = " ".join(f"Sentence number {i} is here." for i in range(200))
    chunks = chunk_text(text, 300, 60)
    assert all(len(c) <= 300 for c in chunks) and len(chunks) > 5
    assert chunks[1].split()[0] in chunks[0]                # the next chunk starts inside the previous one
