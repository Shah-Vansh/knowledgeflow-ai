"""Hybrid search (vector + keyword with rank fusion) and the reranker."""
import pytest

from app import keyword_index, retrieval, vectorstore
from app.config import settings
from tests.conftest import register, upload

ROUTER = ["The router manual. Error E-203 means the PPPoE user name or password is wrong.",
          "Status lights. Amber light means there is no internet connection from the modem."]
BAKERY = ["The bakery opens at six. Bread is baked fresh every morning by the night shift."]


def new_chat_id(client, headers):
    return client.post("/api/chats", headers=headers, json={}).json()["id"]


class WordOverlapReranker:
    """A fake cross-encoder: the score is the number of question words found in the passage, minus 5."""

    def __init__(self):
        self.calls = 0

    def score(self, query, texts):
        self.calls += 1
        terms = keyword_index.query_terms(query)
        return [sum(term in text.lower() for term in terms) - 5.0 for text in texts]


def test_query_terms_drop_common_words_and_keep_codes():
    assert keyword_index.query_terms("What does error E-203 mean on the AX-500?") == ["error", "e-203", "mean", "ax-500"]
    assert keyword_index.query_terms('the "of" and') == []


def test_keyword_search_finds_exact_codes_and_only_for_the_owner(client):
    ana = register(client)
    upload(client, ana, ROUTER, "router.pdf")
    ben = register(client, email="ben@example.com")
    upload(client, ben, ["Ben's notes: error E-203 is also in my file."], "ben.pdf")
    me = client.get("/api/auth/me", headers=ana).json()["id"]
    hits = keyword_index.search(me, "What is E-203?", 5)
    assert [h["filename"] for h in hits] == ["router.pdf"]
    assert "PPPoE" in hits[0]["text"]


def test_rank_fusion_puts_passages_found_by_both_searches_first(client):
    headers = register(client)
    upload(client, headers, ROUTER, "router.pdf")
    upload(client, headers, BAKERY, "bakery.pdf")
    me = client.get("/api/auth/me", headers=headers).json()["id"]
    fused = retrieval.hybrid_candidates(me, "error E-203 PPPoE password", 5)
    assert fused[0].filename == "router.pdf" and fused[0].page == 1


def test_vector_mode_skips_keyword_search(client, monkeypatch):
    headers = register(client)
    upload(client, headers, ROUTER, "router.pdf")
    me = client.get("/api/auth/me", headers=headers).json()["id"]
    monkeypatch.setattr(settings, "RETRIEVAL_MODE", "vector")
    monkeypatch.setattr(keyword_index, "search", lambda *a, **k: pytest.fail("keyword search should not run"))
    assert retrieval.hybrid_candidates(me, "amber light internet", 5)


def test_reranker_orders_passages_and_drops_weak_ones(client, monkeypatch):
    headers = register(client)
    upload(client, headers, ROUTER, "router.pdf")
    upload(client, headers, BAKERY, "bakery.pdf")
    me = client.get("/api/auth/me", headers=headers).json()["id"]
    reranker = WordOverlapReranker()
    retrieval.set_reranker(reranker)
    monkeypatch.setattr(settings, "RERANK_MIN_SCORE", -3.0)      # needs at least 2 question words
    passages = retrieval.search(me, "amber light no internet modem", 5)
    assert reranker.calls == 1
    assert [(p.filename, p.page) for p in passages] == [("router.pdf", 2)]
    assert passages[0].score >= -3.0
    # with attachments (strict=False) the best passages are kept even when weak
    loose = retrieval.search(me, "amber light no internet modem", 5, strict=False)
    assert len(loose) == 3 and loose[0].page == 2


def test_a_failing_reranker_falls_back_to_hybrid_order(client):
    headers = register(client)
    upload(client, headers, ROUTER, "router.pdf")
    me = client.get("/api/auth/me", headers=headers).json()["id"]

    class Broken:
        def score(self, query, texts):
            raise RuntimeError("model crashed")

    retrieval.set_reranker(Broken())
    passages = retrieval.search(me, "error E-203 PPPoE password", 5)
    assert passages and passages[0].page == 1 and passages[0].score is None


def test_chat_answers_use_reranked_passages_and_record_scores(client, llm):
    headers = register(client)
    upload(client, headers, ROUTER, "router.pdf")
    upload(client, headers, BAKERY, "bakery.pdf")
    retrieval.set_reranker(WordOverlapReranker())
    chat_id = new_chat_id(client, headers)
    reply = client.post(f"/api/chats/{chat_id}/messages", headers=headers,
                        json={"content": "What does error E-203 mean for PPPoE?"}).json()
    sources = reply["assistant_message"]["sources"]
    assert sources[0]["filename"] == "router.pdf" and sources[0]["page"] == 1
    assert sources[0]["score"] is not None
    assert "E-203" in llm.by_purpose("answer")[-1]["messages"][-1]["content"]


def test_deleting_a_pdf_or_the_account_clears_the_keyword_index(client):
    headers = register(client)
    doc = upload(client, headers, ROUTER, "router.pdf")
    upload(client, headers, BAKERY, "bakery.pdf")
    me = client.get("/api/auth/me", headers=headers).json()["id"]
    assert keyword_index.search(me, "E-203", 5)
    assert client.delete(f"/api/documents/{doc['id']}", headers=headers).status_code == 204
    assert keyword_index.search(me, "E-203", 5) == []
    assert keyword_index.search(me, "bakery bread", 5)
    client.request("DELETE", "/api/auth/me", headers=headers, json={"password": "correct horse battery"})
    assert keyword_index.count() == 0


def test_older_pdfs_are_added_to_an_empty_keyword_index(client):
    vectorstore.add_chunks(7, 70, "old.pdf", [(1, 0, "An old upload about the E-205 firmware error.")])
    assert keyword_index.count() == 0
    assert keyword_index.rebuild_from_vectorstore() == 1
    assert keyword_index.search(7, "E-205", 5)[0]["filename"] == "old.pdf"
    assert keyword_index.rebuild_from_vectorstore() == 0         # only fills an empty index
