"""Gmail, Google Docs, Drive and Sheets calls made with one user's short-lived access token."""
import base64
import json
import re
from email.message import EmailMessage
from html import unescape
from typing import List

from mcp_server import markdown_docs as md

ID = re.compile(r"^[A-Za-z0-9_-]{5,200}$")
EMAIL = re.compile(r"^[^@\s,;<>]+@[^@\s,;<>]+\.[^@\s,;<>]+$")
DOC_MIME = "application/vnd.google-apps.document"
SHEET_MIME = "application/vnd.google-apps.spreadsheet"
MAX_TEXT = 30_000


class GoogleError(ValueError):
    """A clear, user-facing error (shown to the LLM or the user)."""


def _check_id(value: str, what: str) -> str:
    value = (value or "").strip()
    if not ID.match(value):
        raise GoogleError(f"That is not a valid {what} id")
    return value


def _service(token: str, name: str, version: str):
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build

    return build(name, version, credentials=Credentials(token=token), cache_discovery=False)


def _execute(request):
    from googleapiclient.errors import HttpError

    try:
        return request.execute(num_retries=1)
    except HttpError as exc:
        status = getattr(exc.resp, "status", 0)
        if status == 401:
            raise GoogleError("Google rejected the access token. Connect your Google account again.")
        if status == 403:
            raise GoogleError("Google denied access (missing permission or the API isn't enabled for this project).")
        if status == 404:
            raise GoogleError("Not found (it may not exist, or this Google account can't open it).")
        raise GoogleError(f"Google API error ({status}).")


def _drive_query(mime: str, text: str) -> str:
    query = f"mimeType='{mime}' and trashed=false"
    text = (text or "").strip()
    if text and text != "*":
        escaped = text.replace("\\", "\\\\").replace("'", "\\'")
        query += f" and name contains '{escaped}'"
    return query


def _find_files(token: str, mime: str, text: str, limit: int) -> List[dict]:
    drive = _service(token, "drive", "v3")
    result = _execute(drive.files().list(q=_drive_query(mime, text), pageSize=max(1, min(limit, 20)),
                                         orderBy="modifiedTime desc", fields="files(id,name,modifiedTime)"))
    return result.get("files", [])


# ------------------------------------------------------------------ Gmail

def _header(message: dict, name: str) -> str:
    for header in message.get("payload", {}).get("headers", []):
        if header.get("name", "").lower() == name.lower():
            return header.get("value", "")
    return ""


def _decode(data: str) -> str:
    return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4)).decode("utf-8", errors="replace")


def _body_text(payload: dict) -> str:
    plain, html = [], []

    def walk(part):
        mime = part.get("mimeType", "")
        data = part.get("body", {}).get("data")
        if data and mime == "text/plain":
            plain.append(_decode(data))
        elif data and mime == "text/html":
            html.append(_decode(data))
        for child in part.get("parts", []) or []:
            walk(child)

    walk(payload)
    if plain:
        return "\n".join(plain)
    text = re.sub(r"(?is)<(script|style).*?</\1>", "", "\n".join(html))
    text = re.sub(r"(?i)<br\s*/?>|</p>", "\n", text)
    return unescape(re.sub(r"<[^>]+>", "", text))


def gmail_search(token: str, query: str, max_results: int = 10) -> List[dict]:
    gmail = _service(token, "gmail", "v1")
    query = (query or "").strip()
    listing = _execute(gmail.users().messages().list(userId="me", q=query if query and query != "*" else "in:inbox",
                                                     maxResults=max(1, min(int(max_results or 10), 20))))
    results = []
    for item in listing.get("messages", []):
        message = _execute(gmail.users().messages().get(userId="me", id=item["id"], format="metadata",
                                                        metadataHeaders=["From", "Subject", "Date"]))
        results.append({"id": item["id"], "from": _header(message, "From"), "subject": _header(message, "Subject"),
                        "date": _header(message, "Date"), "snippet": unescape(message.get("snippet", ""))})
    return results


def gmail_read(token: str, message_id: str) -> str:
    message_id = _check_id(message_id, "email")
    message = _execute(_service(token, "gmail", "v1").users().messages().get(userId="me", id=message_id, format="full"))
    body = re.sub(r"\n{3,}", "\n\n", _body_text(message.get("payload", {}))).strip()
    head = "\n".join(f"{name}: {_header(message, name)}" for name in ("From", "To", "Cc", "Date", "Subject")
                     if _header(message, name))
    return f"{head}\n\n{body}"[:MAX_TEXT]


def gmail_create_draft(token: str, to: str, subject: str, body: str) -> dict:
    to = (to or "").strip()
    if not EMAIL.match(to):
        raise GoogleError("The recipient must be one valid email address")
    subject = " ".join((subject or "").split())[:300]
    email = EmailMessage()
    email["To"] = to
    email["Subject"] = subject
    email.set_content((body or "")[:50_000])
    raw = base64.urlsafe_b64encode(email.as_bytes()).decode()
    draft = _execute(_service(token, "gmail", "v1").users().drafts().create(userId="me", body={"message": {"raw": raw}}))
    return {"draft_id": draft.get("id"), "to": to, "subject": subject,
            "note": "Draft saved in Gmail. It has not been sent."}


# ------------------------------------------------------------------ Google Docs

def gdocs_search(token: str, title: str, max_results: int = 10) -> List[dict]:
    return [{"id": f["id"], "title": f["name"], "modified": f.get("modifiedTime", ""),
             "url": f"https://docs.google.com/document/d/{f['id']}/edit"}
            for f in _find_files(token, DOC_MIME, title, int(max_results or 10))]


def gdocs_read(token: str, document_id: str) -> str:
    document_id = _check_id(document_id, "document")
    document = _execute(_service(token, "docs", "v1").documents().get(documentId=document_id))
    return f"# {document.get('title', '')}\n\n{md.doc_to_markdown(document)}"[:MAX_TEXT]


def _write_markdown(docs, document_id: str, markdown: str) -> None:
    """Appends the Markdown at the end of the document: text in batches, each table in three steps."""
    document = _execute(docs.documents().get(documentId=document_id))
    index = md.end_index(document)
    pending = []
    for block in md.to_blocks(markdown) + [None]:
        if block is not None and block.kind != "table":
            pending.append(block)
            continue
        if pending:
            requests, index = md.text_requests(pending, index)
            _execute(docs.documents().batchUpdate(documentId=document_id, body={"requests": requests}))
            pending = []
        if block is None:
            break
        rows, columns = len(block.rows), max(len(r) for r in block.rows)
        _execute(docs.documents().batchUpdate(documentId=document_id, body={"requests": [
            {"insertTable": {"rows": rows, "columns": columns, "location": {"index": index}}}]}))
        document = _execute(docs.documents().get(documentId=document_id))
        table = md.find_table_at(document, index)
        if table:
            fill = md.table_fill_requests(table, block.rows)
            if fill:
                _execute(docs.documents().batchUpdate(documentId=document_id, body={"requests": fill}))
        document = _execute(docs.documents().get(documentId=document_id))
        index = md.end_index(document)


def gdocs_create(token: str, title: str, markdown: str) -> dict:
    title = " ".join((title or "").split())[:200] or "Untitled"
    docs = _service(token, "docs", "v1")
    document = _execute(docs.documents().create(body={"title": title}))
    _write_markdown(docs, document["documentId"], markdown or "")
    return {"id": document["documentId"], "title": title,
            "url": f"https://docs.google.com/document/d/{document['documentId']}/edit"}


def gdocs_edit(token: str, document_id: str, markdown: str, mode: str = "append") -> dict:
    document_id = _check_id(document_id, "document")
    if mode not in ("append", "replace"):
        raise GoogleError("mode must be append or replace")
    docs = _service(token, "docs", "v1")
    if mode == "replace":
        document = _execute(docs.documents().get(documentId=document_id))
        end = md.end_index(document)
        if end > 1:
            _execute(docs.documents().batchUpdate(documentId=document_id, body={"requests": [
                {"deleteContentRange": {"range": {"startIndex": 1, "endIndex": end}}}]}))
    _write_markdown(docs, document_id, markdown or "")
    return {"id": document_id, "mode": mode, "url": f"https://docs.google.com/document/d/{document_id}/edit"}


# ------------------------------------------------------------------ Google Sheets

def gsheets_search(token: str, title: str, max_results: int = 10) -> List[dict]:
    return [{"id": f["id"], "title": f["name"], "modified": f.get("modifiedTime", "")}
            for f in _find_files(token, SHEET_MIME, title, int(max_results or 10))]


def gsheets_read(token: str, spreadsheet_id: str, max_rows: int = 100) -> str:
    spreadsheet_id = _check_id(spreadsheet_id, "spreadsheet")
    sheets = _service(token, "sheets", "v4").spreadsheets()
    meta = _execute(sheets.get(spreadsheetId=spreadsheet_id, fields="properties.title,sheets.properties.title"))
    titles = [s["properties"]["title"] for s in meta.get("sheets", [])][:5]
    parts = [f"# {meta.get('properties', {}).get('title', '')}"]
    if titles:
        ranges = [f"'{t.replace(chr(39), chr(39) * 2)}'!A1:Z{max_rows}" for t in titles]
        values = _execute(sheets.values().batchGet(spreadsheetId=spreadsheet_id, ranges=ranges))
        for title, value_range in zip(titles, values.get("valueRanges", [])):
            rows = value_range.get("values", [])
            parts.append(f"## {title}")
            if not rows:
                parts.append("(empty)")
                continue
            width = max(len(r) for r in rows)
            table = ["| " + " | ".join(str(c).replace("|", "\\|") for c in r + [""] * (width - len(r))) + " |"
                     for r in rows]
            table.insert(1, "|" + "---|" * width)
            parts.append("\n".join(table))
    return "\n\n".join(parts)[:MAX_TEXT]


def as_json(value) -> str:
    return json.dumps(value, ensure_ascii=False, indent=1)
