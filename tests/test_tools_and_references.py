from app.llm import LLMReply
from app.mcp_client import ALLOWED_TOOLS
from tests.conftest import connect_google, register, tool_call


def new_chat(client, headers):
    return client.post("/api/chats", headers=headers, json={}).json()["id"]


def send(client, headers, chat_id, content, **extra):
    return client.post(f"/api/chats/{chat_id}/messages", headers=headers, json={"content": content, **extra})


def test_allow_list_has_exactly_the_seven_google_tools():
    assert ALLOWED_TOOLS == {"gmail_search", "gmail_read", "gmail_create_draft",
                             "gdocs_search", "gdocs_read", "gdocs_create", "gdocs_edit"}


def test_without_google_setup_no_tools_are_offered(client, llm):
    headers = register(client)
    send(client, headers, new_chat(client, headers), "Search my email")
    call = llm.by_purpose("answer")[0]
    assert call["tools"] is None and "Google tools are not available" in call["messages"][0]["content"]
    status = client.get("/api/google/status", headers=headers).json()
    assert status == {"configured": False, "connected": False, "google_email": ""}


def test_tool_call_without_a_connected_account_gives_a_clear_error(client, llm, gateway, google_on):
    headers = register(client)
    llm.answers = [tool_call("gmail_search", query="invoice")]
    response = send(client, headers, new_chat(client, headers), "Find my invoice emails")
    assert response.status_code == 400 and "not connected" in response.json()["detail"]
    assert gateway.tool_calls == []


def test_tool_loop_runs_one_allowed_tool_and_answers(client, llm, gateway, google_on):
    headers = register(client)
    connect_google()
    llm.answers = [tool_call("gmail_search", query="invoice"), LLMReply("You have one invoice email.")]
    response = send(client, headers, new_chat(client, headers), "Find my invoice emails")
    assert response.status_code == 200, response.text
    assert response.json()["assistant_message"]["content"] == "You have one invoice email."
    assert response.json()["assistant_message"]["tool_calls"] == [
        {"name": "gmail_search", "arguments": {"query": "invoice"}, "ok": True}]
    assert gateway.tool_calls == [("gmail_search", {"query": "invoice"}, "fake-google-access-token")]
    final = llm.by_purpose("answer")[-1]["messages"]
    assert final[-1]["role"] == "tool" and "Invoice" in final[-1]["content"]
    usage = client.get("/api/usage", headers=headers).json()[0]
    assert usage["tool_calls"][0]["name"] == "gmail_search"


def test_only_the_first_of_several_tool_calls_runs(client, llm, gateway, google_on):
    from app.llm import ToolCall
    headers = register(client)
    connect_google()
    llm.answers = [LLMReply("", [ToolCall("a", "gdocs_search", {"title": "plan"}),
                                 ToolCall("b", "gmail_search", {"query": "x"})]), LLMReply("Done")]
    send(client, headers, new_chat(client, headers), "Find the plan doc")
    assert [c[0] for c in gateway.tool_calls] == ["gdocs_search"]


def test_tools_outside_the_allow_list_are_refused(client, llm, gateway, google_on):
    headers = register(client)
    connect_google()
    llm.answers = [tool_call("delete_everything"), LLMReply("I can't do that.")]
    response = send(client, headers, new_chat(client, headers), "Delete my files")
    assert gateway.tool_calls == []
    assert response.json()["assistant_message"]["tool_calls"][0]["refused"] is True
    assert "not allowed" in llm.by_purpose("answer")[-1]["messages"][-1]["content"]


def test_tool_rounds_are_limited(client, llm, gateway, google_on, monkeypatch):
    from app.config import settings
    monkeypatch.setattr(settings, "MAX_TOOL_ROUNDS", 2)
    headers = register(client)
    connect_google()
    llm.answers = [tool_call("gmail_search", query="a"), tool_call("gmail_search", query="b"),
                   LLMReply("Final answer")]   # the last call offers no tools
    response = send(client, headers, new_chat(client, headers), "Search a lot")
    assert len(gateway.tool_calls) == 2
    assert response.json()["assistant_message"]["content"] == "Final answer"
    assert llm.by_purpose("answer_final")


def test_long_tool_results_are_trimmed(client, llm, gateway, google_on, monkeypatch):
    from app.config import settings
    monkeypatch.setattr(settings, "MAX_TOOL_RESULT_TOKENS", 20)
    gateway.tool_output = "x" * 5000
    headers = register(client)
    connect_google()
    llm.answers = [tool_call("gdocs_read", document_id="abcdef"), LLMReply("ok")]
    send(client, headers, new_chat(client, headers), "Read the doc")
    tool_message = llm.by_purpose("answer")[-1]["messages"][-1]["content"]
    assert len(tool_message) < 200 and "trimmed" in tool_message


def test_mcp_server_down_gives_503_not_a_made_up_answer(client, llm, gateway, google_on):
    gateway.down = True
    headers = register(client)
    connect_google()
    llm.answers = [tool_call("gmail_search", query="invoice")]
    chat_id = new_chat(client, headers)
    response = send(client, headers, chat_id, "Find invoices")
    assert response.status_code == 503 and "not reachable" in response.json()["detail"]
    assert client.get(f"/api/chats/{chat_id}", headers=headers).json()["messages"] == []   # nothing saved


def test_picked_references_are_read_and_given_to_the_llm(client, llm, gateway, google_on):
    headers = register(client)
    connect_google()
    gateway.resources = {"gdocs://documents/doc12345": "# Plan\n\nLaunch on Friday.",
                         "gmail://messages/msg12345": "From: boss\n\nPlease review."}
    response = send(client, headers, new_chat(client, headers), "Summarize these", references=[
        {"uri": "gdocs://documents/doc12345", "title": "Plan"},
        {"uri": "gmail://messages/msg12345", "title": "Review"}])
    assert response.status_code == 200, response.text
    assert [r[0] for r in gateway.resource_reads] == ["gdocs://documents/doc12345", "gmail://messages/msg12345"]
    assert gateway.tool_calls == []                                # read directly, no tool call
    prompt = llm.by_purpose("answer")[0]["messages"][-1]["content"]
    assert '<reference uri="gdocs://documents/doc12345"' in prompt and "Launch on Friday" in prompt
    assert [r["title"] for r in response.json()["user_message"]["references"]] == ["Plan", "Review"]


def test_pasted_docs_and_sheets_links_become_references(client, llm, gateway, google_on):
    headers = register(client)
    connect_google()
    gateway.resources = {"gdocs://documents/abcDEF_123": "doc text", "gsheets://spreadsheets/sheet-456": "| a |"}
    send(client, headers, new_chat(client, headers),
         "Compare https://docs.google.com/document/d/abcDEF_123/edit and "
         "https://docs.google.com/spreadsheets/d/sheet-456/edit#gid=0")
    assert {r[0] for r in gateway.resource_reads} == {"gdocs://documents/abcDEF_123", "gsheets://spreadsheets/sheet-456"}


def test_more_than_five_references_are_refused(client, gateway, google_on):
    headers = register(client)
    connect_google()
    refs = [{"uri": f"gdocs://documents/doc{i}abcde"} for i in range(6)]
    response = send(client, headers, new_chat(client, headers), "Too many", references=refs)
    assert response.status_code == 422 and "At most 5" in response.json()["detail"]


def test_invalid_reference_uris_are_refused(client, google_on):
    headers = register(client)
    for uri in ["file:///etc/passwd", "gdocs://documents/../x", "gdocs://search/secret", "http://evil.test/"]:
        response = send(client, headers, new_chat(client, headers), "x", references=[{"uri": uri}])
        assert response.status_code == 422, uri


def test_reference_without_google_connected_is_a_clear_error(client, gateway, google_on):
    headers = register(client)
    response = send(client, headers, new_chat(client, headers), "x", references=[{"uri": "gdocs://documents/doc12345"}])
    assert response.status_code == 400 and "not connected" in response.json()["detail"]


def test_reference_search_reads_the_mcp_search_resource(client, gateway, google_on):
    headers = register(client)
    connect_google()
    gateway.resources = {"gdocs://search/q%201": '[{"uri": "gdocs://documents/doc12345", "title": "Q1 plan", '
                                                  '"subtitle": "Modified 2026-01-01"}, {"uri": "bad://x", "title": "x"}]'}
    results = client.get("/api/references/search", headers=headers, params={"kind": "doc", "q": "q 1"})
    assert results.status_code == 200
    assert results.json() == [{"uri": "gdocs://documents/doc12345", "kind": "doc", "title": "Q1 plan",
                               "subtitle": "Modified 2026-01-01"}]
    assert client.get("/api/references/search", headers=headers, params={"kind": "files", "q": "x"}).status_code == 422
    gateway.down = True
    assert client.get("/api/references/search", headers=headers, params={"kind": "doc", "q": "x"}).status_code == 503


def test_google_status_connect_and_disconnect(client, google_on):
    headers = register(client)
    started = client.post("/api/google/connect", headers=headers)
    assert started.status_code == 200
    url = started.json()["url"]
    assert url.startswith("https://accounts.google.com/") and "code_challenge=" in url and "state=" in url
    connect_google()
    status = client.get("/api/google/status", headers=headers).json()
    assert status["connected"] and status["google_email"] == "ana@gmail.example"
    assert client.delete("/api/google/connect", headers=headers).status_code == 204
    assert client.get("/api/google/status", headers=headers).json()["connected"] is False


def test_google_callback_with_unknown_state_does_not_connect(client, google_on):
    response = client.get("/api/google/callback", params={"state": "made-up", "code": "x"}, follow_redirects=False)
    assert response.status_code == 303 and response.headers["location"] == "/google-done.html?google=error"
    cancelled = client.get("/api/google/callback", params={"error": "access_denied"}, follow_redirects=False)
    assert cancelled.headers["location"] == "/google-done.html?google=cancelled"


def test_google_tokens_are_encrypted_at_rest(client, google_on):
    register(client)
    connect_google()
    from app.db import GoogleAccount, SessionLocal
    db = SessionLocal()
    stored = db.query(GoogleAccount).one().encrypted_tokens
    db.close()
    assert "fake-google-access-token" not in stored and "fake-refresh" not in stored
