"""The real MCP server over HTTP, with the Google API calls replaced by fakes."""
import socket
import threading
import time

import httpx
import pytest
import uvicorn

from app.config import settings
from app.mcp_client import MCPGateway, MCPToolError, MCPUnavailable
from mcp_server import google_api, google_server


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="module")
def server_url():
    port = _free_port()
    server = uvicorn.Server(uvicorn.Config(google_server.build_app(), host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(100):
        if server.started:
            break
        time.sleep(0.05)
    yield f"http://127.0.0.1:{port}/mcp"
    server.should_exit = True
    thread.join(timeout=5)


@pytest.fixture
def fake_google(monkeypatch, server_url):
    seen = []

    def gmail_search(token, query, max_results=10):
        seen.append(("gmail_search", token, query))
        return [{"id": "msg12345", "from": "Anna", "subject": "Invoice", "date": "Mon", "snippet": "Due Friday"}]

    def gdocs_read(token, document_id):
        seen.append(("gdocs_read", token, document_id))
        if document_id == "missing1":
            raise google_api.GoogleError("Not found (it may not exist, or this Google account can't open it).")
        return "# Plan\n\nLaunch on Friday."

    def gdocs_search(token, title, max_results=10):
        seen.append(("gdocs_search", token, title))
        return [{"id": "doc12345", "title": "Q1 plan", "modified": "2026-01-02T10:00:00Z", "url": "u"}]

    monkeypatch.setattr(google_api, "gmail_search", gmail_search)
    monkeypatch.setattr(google_api, "gdocs_read", gdocs_read)
    monkeypatch.setattr(google_api, "gdocs_search", gdocs_search)
    monkeypatch.setattr(settings, "MCP_SERVER_URL", server_url)
    return seen


def test_requests_without_the_shared_secret_are_refused(server_url):
    response = httpx.post(server_url, json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
                          headers={"Accept": "application/json, text/event-stream"})
    assert response.status_code == 401
    wrong = httpx.post(server_url, json={}, headers={"X-MCP-Secret": "wrong-secret-value"})
    assert wrong.status_code == 401


def test_tool_call_passes_the_users_google_token(fake_google):
    text = MCPGateway().call_tool("gmail_search", {"query": "invoice"}, "user-token-1")
    assert "Invoice" in text
    assert fake_google == [("gmail_search", "user-token-1", "invoice")]


def test_tool_errors_come_back_as_clear_errors(fake_google):
    with pytest.raises(MCPToolError) as error:
        MCPGateway().call_tool("gdocs_read", {"document_id": "missing1"}, "user-token-1")
    assert "Not found" in str(error.value)


def test_resources_read_documents_and_searches(fake_google):
    gateway = MCPGateway()
    assert "Launch on Friday" in gateway.read_resource("gdocs://documents/doc12345", "tok")
    results = gateway.read_resource("gdocs://search/q%201", "tok")
    assert '"uri": "gdocs://documents/doc12345"' in results and "Modified 2026-01-02" in results
    assert ("gdocs_search", "tok", "q 1") in fake_google                   # the query is URL-decoded


def test_server_lists_the_seven_tools_and_six_resource_templates():
    import asyncio
    tools = asyncio.run(google_server.mcp.list_tools())
    templates = asyncio.run(google_server.mcp.list_resource_templates())
    assert {t.name for t in tools} == {"gmail_search", "gmail_read", "gmail_create_draft", "gdocs_search",
                                       "gdocs_read", "gdocs_create", "gdocs_edit"}
    assert {t.uriTemplate for t in templates} == {
        "gdocs://search/{query}", "gsheets://search/{query}", "gmail://search/{query}",
        "gdocs://documents/{document_id}", "gsheets://spreadsheets/{spreadsheet_id}", "gmail://messages/{message_id}"}


def test_server_down_raises_mcp_unavailable(monkeypatch):
    monkeypatch.setattr(settings, "MCP_SERVER_URL", f"http://127.0.0.1:{_free_port()}/mcp")
    with pytest.raises(MCPUnavailable):
        MCPGateway().call_tool("gmail_search", {"query": "x"}, "tok")


def test_ids_and_recipients_are_validated():
    with pytest.raises(google_api.GoogleError):
        google_api._check_id("../../etc", "document")
    with pytest.raises(google_api.GoogleError):
        google_api.gmail_create_draft("tok", "a@b.com, c@d.com", "s", "b")
    assert google_api._drive_query(google_api.DOC_MIME, "it's") .endswith("name contains 'it\\'s'")


def test_prompts_are_listed_with_their_arguments(fake_google):
    prompts = {p["name"]: p for p in MCPGateway().list_prompts()}
    assert set(prompts) == {"summarize", "keypoints", "explain", "compare", "quiz", "email", "doc", "inbox"}
    assert prompts["compare"]["title"] == "Compare"
    assert [(a["name"], a["required"]) for a in prompts["compare"]["arguments"]] == [("first", True), ("second", True)]
    assert prompts["summarize"]["arguments"][0]["required"] is False


def test_a_prompt_is_filled_in_without_a_google_token(fake_google):
    text = MCPGateway().get_prompt("quiz", {"topic": "tax rules", "count": "3"})
    assert "3 multiple-choice questions about tax rules" in text
    assert fake_google == []                  # prompts never call Google


def test_a_prompt_missing_a_required_argument_is_a_clear_error(fake_google):
    with pytest.raises(MCPToolError):
        MCPGateway().get_prompt("compare", {"first": "a.pdf"})
    with pytest.raises(MCPToolError):
        MCPGateway().get_prompt("no_such_prompt", {})
