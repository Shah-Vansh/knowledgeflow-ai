"""Talks to the Google MCP server (mcp_server/google_server.py) over streamable HTTP.

Each call sends the user's short-lived Google access token and the shared secret as
headers. Calls are synchronous for the rest of the app (asyncio.run inside a worker thread).
"""
import asyncio
import time
from typing import List, Optional

from app.config import settings
from app.usage import current_recorder


class MCPUnavailable(RuntimeError):
    def __init__(self):
        super().__init__("The Google tools server (MCP) is not reachable. Start it with "
                         "\"python -m mcp_server.google_server\" and check that MCP_SHARED_SECRET is the same for both.")


class MCPToolError(RuntimeError):
    """The tool ran but reported an error (for example: document not found)."""


def _headers(google_token: str) -> dict:
    return {"X-MCP-Secret": settings.MCP_SHARED_SECRET, "X-Google-Token": google_token}


def _text_of(contents) -> str:
    parts = []
    for item in contents or []:
        text = getattr(item, "text", None)
        if text:
            parts.append(text)
    return "\n".join(parts)


class MCPGateway:
    async def _session_call(self, google_token: str, action):
        import httpx
        from mcp import ClientSession
        from mcp.client.streamable_http import streamable_http_client

        timeout = httpx.Timeout(settings.MCP_TIMEOUT_SECONDS)
        async with httpx.AsyncClient(headers=_headers(google_token), timeout=timeout) as http:
            async with streamable_http_client(settings.MCP_SERVER_URL, http_client=http) as (read, write, _):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    return await action(session)

    def _run(self, google_token: str, action):
        try:
            return asyncio.run(self._session_call(google_token, action))
        except (MCPToolError, MCPUnavailable):
            raise
        except BaseException as exc:          # connection refused, timeouts, task groups
            if _is_tool_error(exc):
                raise _is_tool_error(exc)
            raise MCPUnavailable() from exc

    def call_tool(self, name: str, arguments: dict, google_token: str) -> str:
        async def action(session):
            result = await session.call_tool(name, arguments)
            text = _text_of(result.content)
            if result.isError:
                raise MCPToolError(text or f"The {name} tool failed")
            return text

        started = time.perf_counter()
        ok = False
        try:
            text = self._run(google_token, action)
            ok = True
            return text
        finally:
            recorder = current_recorder()
            if recorder:
                recorder.record_tool(name, (time.perf_counter() - started) * 1000, ok)

    def read_resource(self, uri: str, google_token: str) -> str:
        async def action(session):
            from pydantic import AnyUrl

            try:
                result = await session.read_resource(AnyUrl(uri))
            except Exception as exc:
                raise MCPToolError(f"Could not read {uri}: {exc}")
            return _text_of(result.contents)

        return self._run(google_token, action)

    def list_prompts(self, google_token: str = "") -> List[dict]:
        """The server's prompts: the / commands in the chat box."""
        async def action(session):
            result = await session.list_prompts()
            return [{"name": p.name, "title": p.title or p.name, "description": p.description or "",
                     "arguments": [{"name": a.name, "description": a.description or "", "required": bool(a.required)}
                                   for a in p.arguments or []]}
                    for p in result.prompts]

        return self._run(google_token, action)

    def get_prompt(self, name: str, arguments: dict, google_token: str = "") -> str:
        """Fills in one prompt and returns its text (the user messages joined)."""
        async def action(session):
            try:
                result = await session.get_prompt(name, arguments)
            except Exception as exc:
                raise MCPToolError(f"Could not use the /{name} command: {exc}")
            return "\n\n".join(m.content.text for m in result.messages
                               if m.role == "user" and getattr(m.content, "text", None))

        return self._run(google_token, action)


def _is_tool_error(exc: BaseException) -> Optional[MCPToolError]:
    """Errors raised inside the session come back wrapped in exception groups."""
    if isinstance(exc, MCPToolError):
        return exc
    for inner in getattr(exc, "exceptions", []) or []:
        found = _is_tool_error(inner)
        if found:
            return found
    return None


_gateway: Optional[MCPGateway] = None


def get_gateway() -> MCPGateway:
    global _gateway
    if _gateway is None:
        _gateway = MCPGateway()
    return _gateway


def set_gateway(gateway: Optional[MCPGateway]) -> None:
    """Tests replace the gateway with an in-memory fake."""
    global _gateway
    _gateway = gateway


# The only tools the LLM may call. Anything else it asks for is refused.
TOOLS: List[dict] = [
    {"type": "function", "function": {
        "name": "gmail_search",
        "description": "Search the user's Gmail. Uses Gmail search syntax, e.g. 'from:anna invoice newer_than:30d'.",
        "parameters": {"type": "object", "properties": {
            "query": {"type": "string", "description": "Gmail search query"},
            "max_results": {"type": "integer", "minimum": 1, "maximum": 20},
        }, "required": ["query"]}}},
    {"type": "function", "function": {
        "name": "gmail_read",
        "description": "Read one email (sender, recipients, subject, date and body) by its message id. Get the id from gmail_search first.",
        "parameters": {"type": "object", "properties": {
            "message_id": {"type": "string"},
        }, "required": ["message_id"]}}},
    {"type": "function", "function": {
        "name": "gmail_create_draft",
        "description": "Create a draft email in the user's Gmail. It is NOT sent; the user sends it themselves.",
        "parameters": {"type": "object", "properties": {
            "to": {"type": "string", "description": "Recipient email address"},
            "subject": {"type": "string"},
            "body": {"type": "string", "description": "Plain-text body"},
        }, "required": ["to", "subject", "body"]}}},
    {"type": "function", "function": {
        "name": "gdocs_search",
        "description": "Find the user's Google Docs whose title contains the given text.",
        "parameters": {"type": "object", "properties": {
            "title": {"type": "string"},
            "max_results": {"type": "integer", "minimum": 1, "maximum": 20},
        }, "required": ["title"]}}},
    {"type": "function", "function": {
        "name": "gdocs_read",
        "description": "Read a Google Doc's text (tables as Markdown) by its document id. Get the id from gdocs_search first.",
        "parameters": {"type": "object", "properties": {
            "document_id": {"type": "string"},
        }, "required": ["document_id"]}}},
    {"type": "function", "function": {
        "name": "gdocs_create",
        "description": "Create a new Google Doc. The content is Markdown (headings, bold, italic, lists, tables).",
        "parameters": {"type": "object", "properties": {
            "title": {"type": "string"},
            "markdown": {"type": "string"},
        }, "required": ["title", "markdown"]}}},
    {"type": "function", "function": {
        "name": "gdocs_edit",
        "description": "Add Markdown content to the end of a Google Doc, or replace its whole content. Get the id from gdocs_search first.",
        "parameters": {"type": "object", "properties": {
            "document_id": {"type": "string"},
            "markdown": {"type": "string"},
            "mode": {"type": "string", "enum": ["append", "replace"]},
        }, "required": ["document_id", "markdown"]}}},
]
ALLOWED_TOOLS = frozenset(tool["function"]["name"] for tool in TOOLS)
