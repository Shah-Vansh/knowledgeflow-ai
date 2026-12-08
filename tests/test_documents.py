from app import vectorstore
from tests.conftest import make_pdf, register, upload


def test_upload_stores_chunks_in_chroma(client):
    headers = register(client)
    document = upload(client, headers, ["Apples are red. " * 80, "Bananas are yellow. " * 80], filename="fruit.pdf")
    assert document["page_count"] == 2 and document["chunk_count"] >= 2
    passages = vectorstore.search(1, "yellow bananas", 3)
    assert passages and passages[0].filename == "fruit.pdf" and passages[0].page == 2


def test_only_pdfs_are_accepted(client):
    headers = register(client)
    text = client.post("/api/documents", headers=headers, files={"file": ("notes.txt", b"hello", "text/plain")})
    assert text.status_code == 415
    renamed = client.post("/api/documents", headers=headers, files={"file": ("fake.pdf", b"<html>x</html>", "application/pdf")})
    assert renamed.status_code == 415


def test_broken_and_empty_pdfs_are_refused_clearly(client):
    headers = register(client)
    broken = client.post("/api/documents", headers=headers, files={"file": ("b.pdf", b"%PDF-1.7 garbage", "application/pdf")})
    assert broken.status_code == 422
    blank = client.post("/api/documents", headers=headers, files={"file": ("blank.pdf", make_pdf([""]), "application/pdf")})
    assert blank.status_code == 422 and "No text" in blank.json()["detail"]


def test_duplicate_upload_is_refused(client):
    headers = register(client)
    data = make_pdf(["Same content."])
    first = client.post("/api/documents", headers=headers, files={"file": ("a.pdf", data, "application/pdf")})
    assert first.status_code == 201
    again = client.post("/api/documents", headers=headers, files={"file": ("copy.pdf", data, "application/pdf")})
    assert again.status_code == 409


def test_size_limit(client, monkeypatch):
    from app.config import settings
    monkeypatch.setattr(settings, "MAX_UPLOAD_MB", 1)
    headers = register(client)
    big = b"%PDF-1.7\n" + b"0" * (1024 * 1024 + 10)
    assert client.post("/api/documents", headers=headers, files={"file": ("big.pdf", big, "application/pdf")}).status_code == 413


def test_page_limit(client, monkeypatch):
    from app.config import settings
    monkeypatch.setattr(settings, "MAX_PDF_PAGES", 2)
    headers = register(client)
    response = client.post("/api/documents", headers=headers,
                           files={"file": ("long.pdf", make_pdf(["a", "b", "c"]), "application/pdf")})
    assert response.status_code == 422 and "limit" in response.json()["detail"]


def test_list_view_and_delete(client, tmp_path):
    headers = register(client)
    document = upload(client, headers, ["Some text about rivers."], filename="../../evil name?.pdf")
    assert document["filename"] == "evil name_.pdf"
    listed = client.get("/api/documents", headers=headers).json()
    assert [d["id"] for d in listed] == [document["id"]]
    pdf = client.get(f"/api/documents/{document['id']}/file", headers=headers)
    assert pdf.status_code == 200 and pdf.headers["content-type"] == "application/pdf"
    assert pdf.content.startswith(b"%PDF-")

    assert client.delete(f"/api/documents/{document['id']}", headers=headers).status_code == 204
    assert client.get(f"/api/documents/{document['id']}", headers=headers).status_code == 404
    assert vectorstore.search(1, "rivers", 5) == []
    assert list((tmp_path / "uploads").rglob("*.pdf")) == []


def test_users_cannot_see_each_others_documents(client):
    ana = register(client)
    ben = register(client, "ben@example.com")
    document = upload(client, ana, ["Ana's secret plans about the moon."])
    for method, path in [("GET", f"/api/documents/{document['id']}"), ("GET", f"/api/documents/{document['id']}/file"),
                         ("DELETE", f"/api/documents/{document['id']}")]:
        assert client.request(method, path, headers=ben).status_code == 404
    assert client.get("/api/documents", headers=ben).json() == []
    assert vectorstore.search(2, "secret plans moon", 5) == []
