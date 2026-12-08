"""@ references: Google Docs, Sheets and emails picked in the chat box (or pasted as links).

Every reference is an MCP resource URI. Its content is read through the MCP server and
given to the LLM directly, so the LLM doesn't need a tool call to read it.
"""
import json
import re
from dataclasses import dataclass
from typing import List
from urllib.parse import quote

from app.config import settings

_ID = r"[A-Za-z0-9_-]{5,200}"
URI_PATTERNS = {
    "doc": re.compile(rf"^gdocs://documents/({_ID})$"),
    "sheet": re.compile(rf"^gsheets://spreadsheets/({_ID})$"),
    "email": re.compile(rf"^gmail://messages/({_ID})$"),
}
_DOC_LINK = re.compile(rf"https://docs\.google\.com/document/(?:u/\d+/)?d/({_ID})")
_SHEET_LINK = re.compile(rf"https://docs\.google\.com/spreadsheets/(?:u/\d+/)?d/({_ID})")
SEARCH_URIS = {"doc": "gdocs://search/{q}", "sheet": "gsheets://search/{q}", "email": "gmail://search/{q}"}


class ReferenceError(ValueError):
    pass


@dataclass
class Reference:
    uri: str
    kind: str
    title: str = ""


def kind_of(uri: str) -> str:
    for kind, pattern in URI_PATTERNS.items():
        if pattern.match(uri):
            return kind
    raise ReferenceError(f"Not a supported reference: {uri[:80]}")


def links_in(text: str) -> List[str]:
    """Resource URIs for Google Docs / Sheets links pasted into a message."""
    uris = [f"gdocs://documents/{m}" for m in _DOC_LINK.findall(text or "")]
    uris += [f"gsheets://spreadsheets/{m}" for m in _SHEET_LINK.findall(text or "")]
    return uris


def collect(picked: List[dict], message: str) -> List[Reference]:
    """Picked references plus pasted links, without duplicates, at most MAX_REFERENCES."""
    references: List[Reference] = []
    seen = set()
    for item in list(picked or []) + [{"uri": uri} for uri in links_in(message)]:
        uri = str(item.get("uri", "")).strip()
        if not uri or uri in seen:
            continue
        references.append(Reference(uri=uri, kind=kind_of(uri), title=str(item.get("title") or "")[:200]))
        seen.add(uri)
    if len(references) > settings.MAX_REFERENCES:
        raise ReferenceError(f"At most {settings.MAX_REFERENCES} @ references per message")
    return references


def search_uri(kind: str, query: str) -> str:
    if kind not in SEARCH_URIS:
        raise ReferenceError("kind must be doc, sheet or email")
    return SEARCH_URIS[kind].format(q=quote(query.strip()[:100] or "*", safe=""))


def parse_search_results(text: str) -> List[dict]:
    """The MCP search resources return a JSON list of {uri, title, subtitle}."""
    try:
        items = json.loads(text or "[]")
    except ValueError:
        return []
    results = []
    for item in items if isinstance(items, list) else []:
        uri = str(item.get("uri", ""))
        try:
            kind = kind_of(uri)
        except ReferenceError:
            continue
        results.append({"uri": uri, "kind": kind, "title": str(item.get("title", ""))[:200],
                        "subtitle": str(item.get("subtitle", ""))[:200]})
    return results
