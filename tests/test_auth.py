from app import vectorstore
from tests.conftest import register, upload


def test_register_login_and_me(client):
    headers = register(client)
    me = client.get("/api/auth/me", headers=headers)
    assert me.status_code == 200 and me.json()["email"] == "ana@example.com"
    assert "password_hash" not in me.json()


def test_email_is_case_insensitive_and_unique(client):
    register(client, "Ana@Example.com")
    again = client.post("/api/auth/register", json={"email": "ana@example.com", "password": "another long password"})
    assert again.status_code == 409


def test_weak_password_and_bad_email_are_refused(client):
    assert client.post("/api/auth/register", json={"email": "a@b.co", "password": "short"}).status_code == 422
    assert client.post("/api/auth/register", json={"email": "not-an-email", "password": "long enough pw"}).status_code == 422


def test_wrong_password_and_unknown_email_give_the_same_answer(client):
    register(client)
    wrong = client.post("/api/auth/login", json={"email": "ana@example.com", "password": "wrong password!"})
    unknown = client.post("/api/auth/login", json={"email": "nobody@example.com", "password": "wrong password!"})
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()


def test_requests_without_a_valid_token_are_refused(client):
    assert client.get("/api/auth/me").status_code == 401
    assert client.get("/api/auth/me", headers={"Authorization": "Bearer nonsense"}).status_code == 401
    headers = register(client)
    tampered = headers["Authorization"][:-4] + "AAAA"
    assert client.get("/api/auth/me", headers={"Authorization": tampered}).status_code == 401


def test_logout_everywhere_invalidates_old_tokens(client):
    headers = register(client)
    assert client.post("/api/auth/logout-all", headers=headers).status_code == 204
    assert client.get("/api/auth/me", headers=headers).status_code == 401


def test_login_is_locked_after_repeated_failures(client, monkeypatch):
    from app.config import settings
    monkeypatch.setattr(settings, "RATE_LIMIT_AUTH_PER_MINUTE", 1000)
    register(client)
    for _ in range(10):
        client.post("/api/auth/login", json={"email": "ana@example.com", "password": "wrong password!"})
    locked = client.post("/api/auth/login", json={"email": "ana@example.com", "password": "correct horse battery"})
    assert locked.status_code == 429 and "Retry-After" in locked.headers


def test_register_is_rate_limited_per_address(client, monkeypatch):
    from app.config import settings
    monkeypatch.setattr(settings, "RATE_LIMIT_AUTH_PER_MINUTE", 2)
    client.post("/api/auth/register", json={"email": "a1@example.com", "password": "long enough pw"})
    client.post("/api/auth/register", json={"email": "a2@example.com", "password": "long enough pw"})
    third = client.post("/api/auth/register", json={"email": "a3@example.com", "password": "long enough pw"})
    assert third.status_code == 429


def test_delete_account_removes_everything(client, tmp_path):
    headers = register(client)
    document = upload(client, headers, ["The lighthouse opened in 1902."])
    chat = client.post("/api/chats", headers=headers, json={}).json()
    client.post(f"/api/chats/{chat['id']}/messages", headers=headers, json={"content": "When did it open?"})

    assert client.request("DELETE", "/api/auth/me", headers=headers, json={"password": "wrong password!"}).status_code == 401
    assert client.request("DELETE", "/api/auth/me", headers=headers,
                          json={"password": "correct horse battery"}).status_code == 204

    assert client.get("/api/auth/me", headers=headers).status_code == 401
    assert vectorstore.search(1, "lighthouse", 5) == []
    assert not (tmp_path / "uploads" / "1" / f"{document['id']}.pdf").exists()
    from app.db import Chat, Document, Message, SessionLocal, UsageLog
    db = SessionLocal()
    assert db.query(Document).count() == db.query(Chat).count() == db.query(Message).count() == 0
    assert db.query(UsageLog).count() == 0
    db.close()
    # the email can be registered again
    register(client)
