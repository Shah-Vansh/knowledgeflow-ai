"""The Google MCP server: Gmail, Google Docs and Sheets as MCP tools and resources.

Run it with:  python -m mcp_server.google_server      (listens on 127.0.0.1:8001/mcp)

It stores nothing. Every request must carry two headers from the KnowledgeFlow app:
  X-MCP-Secret    the shared secret (MCP_SHARED_SECRET in .env); other callers get 401
  X-Google-Token  the signed-in user's short-lived Google access token

Tools (the LLM calls them):   gmail_search, gmail_read, gmail_create_draft,
                              gdocs_search, gdocs_read, gdocs_create, gdocs_edit
Prompts (/ commands):        summarize, keypoints, explain, compare, quiz, email, doc, inbox
Resources (@ references):     gdocs://search/{query}, gsheets://search/{query}, gmail://search/{query}
                              gdocs://documents/{id}, gsheets://spreadsheets/{id}, gmail://messages/{id}
"""
import hmac
import json
from urllib.parse import unquote

from mcp.server.fastmcp import Context, FastMCP

from app.config import settings
from mcp_server import google_api as g

mcp = FastMCP("knowledgeflow-google", stateless_http=True, json_response=True)


def _token(ctx: Context) -> str:
    request = getattr(ctx.request_context, "request", None)
    token = request.headers.get("x-google-token", "") if request is not None else ""
    if not token:
        raise g.GoogleError("No Google access token was sent. Connect your Google account in KnowledgeFlow.")
    return token


# ------------------------------------------------------------------ tools

@mcp.tool()
def gmail_search(query: str, ctx: Context, max_results: int = 10) -> str:
    """Search Gmail with Gmail search syntax (e.g. 'from:anna invoice newer_than:30d'). Returns id, from, subject, date, snippet."""
    return g.as_json(g.gmail_search(_token(ctx), query, max_results))


@mcp.tool()
def gmail_read(message_id: str, ctx: Context) -> str:
    """Read one email: headers and plain-text body."""
    return g.gmail_read(_token(ctx), message_id)


@mcp.tool()
def gmail_create_draft(to: str, subject: str, body: str, ctx: Context) -> str:
    """Create a Gmail draft. It is never sent; the user sends it from Gmail."""
    return g.as_json(g.gmail_create_draft(_token(ctx), to, subject, body))


@mcp.tool()
def gdocs_search(title: str, ctx: Context, max_results: int = 10) -> str:
    """Find Google Docs whose title contains the text."""
    return g.as_json(g.gdocs_search(_token(ctx), title, max_results))


@mcp.tool()
def gdocs_read(document_id: str, ctx: Context) -> str:
    """Read a Google Doc as Markdown (headings, lists and tables)."""
    return g.gdocs_read(_token(ctx), document_id)


@mcp.tool()
def gdocs_create(title: str, markdown: str, ctx: Context) -> str:
    """Create a Google Doc from Markdown. Headings, bold, italic, lists, links and tables become Docs formatting."""
    return g.as_json(g.gdocs_create(_token(ctx), title, markdown))


@mcp.tool()
def gdocs_edit(document_id: str, markdown: str, ctx: Context, mode: str = "append") -> str:
    """Append Markdown to the end of a Google Doc (mode=append) or replace its content (mode=replace)."""
    return g.as_json(g.gdocs_edit(_token(ctx), document_id, markdown, mode))


# ------------------------------------------------------------------ resources

def _search_items(kind: str, items: list) -> str:
    if kind == "email":
        return json.dumps([{"uri": f"gmail://messages/{m['id']}", "title": m["subject"] or "(no subject)",
                            "subtitle": f"{m['from']} · {m['date']}"} for m in items])
    scheme = "gdocs://documents" if kind == "doc" else "gsheets://spreadsheets"
    return json.dumps([{"uri": f"{scheme}/{f['id']}", "title": f["title"],
                        "subtitle": f"Modified {f['modified'][:10]}"} for f in items])


@mcp.resource("gdocs://search/{query}", mime_type="application/json")
def search_docs(query: str, ctx: Context) -> str:
    """Google Docs whose title contains the query ('*' = most recent)."""
    return _search_items("doc", g.gdocs_search(_token(ctx), unquote(query), 10))


@mcp.resource("gsheets://search/{query}", mime_type="application/json")
def search_sheets(query: str, ctx: Context) -> str:
    """Google Sheets whose title contains the query ('*' = most recent)."""
    return _search_items("sheet", g.gsheets_search(_token(ctx), unquote(query), 10))


@mcp.resource("gmail://search/{query}", mime_type="application/json")
def search_emails(query: str, ctx: Context) -> str:
    """Emails matching a Gmail search ('*' = latest in the inbox)."""
    return _search_items("email", g.gmail_search(_token(ctx), unquote(query), 10))


@mcp.resource("gdocs://documents/{document_id}", mime_type="text/markdown")
def document(document_id: str, ctx: Context) -> str:
    """The content of one Google Doc."""
    return g.gdocs_read(_token(ctx), document_id)


@mcp.resource("gsheets://spreadsheets/{spreadsheet_id}", mime_type="text/markdown")
def spreadsheet(spreadsheet_id: str, ctx: Context) -> str:
    """The first sheets of a spreadsheet as Markdown tables."""
    return g.gsheets_read(_token(ctx), spreadsheet_id)


@mcp.resource("gmail://messages/{message_id}", mime_type="text/plain")
def email(message_id: str, ctx: Context) -> str:
    """One email: headers and body."""
    return g.gmail_read(_token(ctx), message_id)


# ------------------------------------------------------------------ prompts (the / commands in the chat box)
# They only build the message text, so they work without a Google token.

def _about(topic: str) -> str:
    topic = (topic or "").strip()
    return f" about {topic}" if topic else ""


@mcp.prompt(title="Summarize my PDFs")
def summarize(topic: str = "") -> str:
    """A short summary of the PDFs, optionally about one topic."""
    return (f"Summarize my PDFs{_about(topic)} in one short paragraph, then list the 5 most important points. "
            "Cite the file and page for every point.")


@mcp.prompt(title="Key points")
def keypoints(topic: str) -> str:
    """The main facts, numbers and dates on a topic, as a list."""
    return (f"List the key facts, numbers and dates in my PDFs{_about(topic)}. "
            "One line each, with the file and page.")


@mcp.prompt(title="Explain simply")
def explain(topic: str) -> str:
    """Explain something from the PDFs in plain words."""
    return (f"Explain {topic.strip()} as if to someone new to it, using only what my PDFs say. "
            "Use short sentences and one example, and cite the pages you used.")


@mcp.prompt(title="Compare")
def compare(first: str, second: str) -> str:
    """Compare two documents or topics side by side."""
    return (f"Compare {first.strip()} and {second.strip()} using my PDFs. "
            "Give a table of the main differences and similarities, then a one-line conclusion. Cite the pages.")


@mcp.prompt(title="Quiz me")
def quiz(topic: str = "", count: str = "5") -> str:
    """Practice questions with answers, to test yourself."""
    number = count.strip() if count.strip().isdigit() and 1 <= int(count.strip()) <= 20 else "5"
    return (f"Write {number} multiple-choice questions{_about(topic)} from my PDFs. "
            "Give 4 options each, then list the answers at the end with the page each one comes from.")


@mcp.prompt(name="email", title="Draft an email")
def email_draft(to: str, about: str) -> str:
    """Write a Gmail draft based on the PDFs (it is not sent)."""
    return (f"Using my PDFs, write a short, polite email to {to.strip()} about {about.strip()}, "
            "and save it as a Gmail draft. Show me the text you saved.")


@mcp.prompt(name="doc", title="Make a Google Doc")
def make_doc(title: str, about: str) -> str:
    """Turn what the PDFs say into a new, formatted Google Doc."""
    return (f"Create a Google Doc titled \"{title.strip()}\" with well-formatted notes about {about.strip()} "
            "from my PDFs: headings, bullet points and a table where it helps. Give me the link.")


@mcp.prompt(title="Search my email")
def inbox(query: str) -> str:
    """Find emails and sum up what they say."""
    return (f"Search my Gmail for \"{query.strip()}\", read the most relevant emails "
            "and sum up what they say, with the sender and date of each.")


# ------------------------------------------------------------------ HTTP app with the shared-secret check

class RequireSharedSecret:
    """Only the KnowledgeFlow app (which knows MCP_SHARED_SECRET) may use this server."""

    def __init__(self, app, secret: str):
        self.app = app
        self.secret = secret.encode()

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            sent = dict(scope.get("headers") or []).get(b"x-mcp-secret", b"")
            if not self.secret or not hmac.compare_digest(sent, self.secret):
                body = b'{"error":"unauthorized"}'
                await send({"type": "http.response.start", "status": 401,
                            "headers": [(b"content-type", b"application/json")]})
                await send({"type": "http.response.body", "body": body})
                return
        await self.app(scope, receive, send)


def build_app():
    return RequireSharedSecret(mcp.streamable_http_app(), settings.MCP_SHARED_SECRET)


def main() -> None:
    import uvicorn

    if len(settings.MCP_SHARED_SECRET) < 16:
        raise SystemExit("Set MCP_SHARED_SECRET (at least 16 random characters) in .env first.")
    uvicorn.run(build_app(), host="127.0.0.1", port=8001, log_level="info")


if __name__ == "__main__":
    main()
