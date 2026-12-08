"""Markdown <-> Google Docs.

to_blocks() parses Markdown into simple blocks; text_requests() turns text blocks into Docs
API batchUpdate requests and table_fill_requests() fills an inserted table. doc_to_markdown()
goes the other way, for reading a document.

Docs API indexes count UTF-16 code units, so lengths are measured with utf16_len().
"""
import re
from dataclasses import dataclass, field
from typing import List, Optional, Tuple

HEADING = re.compile(r"^(#{1,6})\s+(.*)$")
BULLET = re.compile(r"^\s*[-*+]\s+(.*)$")
NUMBERED = re.compile(r"^\s*\d+[.)]\s+(.*)$")
TABLE_ROW = re.compile(r"^\s*\|(.*)\|\s*$")
TABLE_RULE = re.compile(r"^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)*\|?\s*$")
INLINE = re.compile(r"\*\*(.+?)\*\*|__(.+?)__|\*(.+?)\*|(?<!\w)_(.+?)_(?!\w)|`(.+?)`|\[([^\]]+)\]\((https?://[^)\s]+)\)")


def utf16_len(text: str) -> int:
    return len(text.encode("utf-16-le")) // 2


@dataclass
class Span:
    start: int           # UTF-16 offset in the block's text
    end: int
    bold: bool = False
    italic: bool = False
    code: bool = False
    link: Optional[str] = None


@dataclass
class Block:
    kind: str            # heading, paragraph, bullet, numbered, table
    text: str = ""
    level: int = 0
    spans: List[Span] = field(default_factory=list)
    rows: List[List[str]] = field(default_factory=list)


def parse_inline(text: str) -> Tuple[str, List[Span]]:
    """'a **b** c' -> ('a b c', [Span(bold on 'b')])."""
    out, spans, position = [], [], 0
    for match in INLINE.finditer(text):
        out.append(text[position:match.start()])
        bold, underscore_bold, italic, underscore_italic, code, link_text, url = match.groups()
        inner = next(v for v in (bold, underscore_bold, italic, underscore_italic, code, link_text) if v is not None)
        start = utf16_len("".join(out))
        out.append(inner)
        spans.append(Span(start, start + utf16_len(inner), bold=bool(bold or underscore_bold),
                          italic=bool(italic or underscore_italic), code=code is not None, link=url))
        position = match.end()
    out.append(text[position:])
    return "".join(out), spans


def _cells(line: str) -> List[str]:
    return [cell.strip() for cell in TABLE_ROW.match(line).group(1).split("|")]


def to_blocks(markdown: str) -> List[Block]:
    lines = (markdown or "").replace("\r\n", "\n").split("\n")
    blocks: List[Block] = []
    paragraph: List[str] = []

    def flush():
        if paragraph:
            text, spans = parse_inline(" ".join(s.strip() for s in paragraph))
            blocks.append(Block("paragraph", text, spans=spans))
            paragraph.clear()

    i = 0
    while i < len(lines):
        line = lines[i]
        if TABLE_ROW.match(line) and i + 1 < len(lines) and TABLE_RULE.match(lines[i + 1]):
            flush()
            rows = [_cells(line)]
            i += 2
            while i < len(lines) and TABLE_ROW.match(lines[i]):
                rows.append(_cells(lines[i]))
                i += 1
            width = max(len(r) for r in rows)
            blocks.append(Block("table", rows=[r + [""] * (width - len(r)) for r in rows]))
            continue
        if not line.strip():
            flush()
        elif HEADING.match(line):
            flush()
            hashes, text = HEADING.match(line).groups()
            text, spans = parse_inline(text.strip())
            blocks.append(Block("heading", text, level=len(hashes), spans=spans))
        elif BULLET.match(line) and not re.match(r"^\s*([-*_])\s*\1\s*\1", line):
            flush()
            text, spans = parse_inline(BULLET.match(line).group(1).strip())
            blocks.append(Block("bullet", text, spans=spans))
        elif NUMBERED.match(line):
            flush()
            text, spans = parse_inline(NUMBERED.match(line).group(1).strip())
            blocks.append(Block("numbered", text, spans=spans))
        else:
            paragraph.append(line)
        i += 1
    flush()
    return blocks


def _style_spans(spans: List[Span], base: int) -> List[dict]:
    requests = []
    for span in spans:
        style, fields = {}, []
        if span.bold:
            style["bold"] = True
            fields.append("bold")
        if span.italic:
            style["italic"] = True
            fields.append("italic")
        if span.code:
            style["weightedFontFamily"] = {"fontFamily": "Courier New"}
            fields.append("weightedFontFamily")
        if span.link:
            style["link"] = {"url": span.link}
            fields.append("link")
        if fields and span.end > span.start:
            requests.append({"updateTextStyle": {
                "range": {"startIndex": base + span.start, "endIndex": base + span.end},
                "textStyle": style, "fields": ",".join(fields)}})
    return requests


def text_requests(blocks: List[Block], index: int) -> Tuple[List[dict], int]:
    """Requests that insert the (non-table) blocks at `index`, one after another. Returns (requests, new index)."""
    requests: List[dict] = []
    for block in blocks:
        text = block.text + "\n"
        length = utf16_len(text)
        requests.append({"insertText": {"location": {"index": index}, "text": text}})
        paragraph = {"startIndex": index, "endIndex": index + length}
        # Clear what the new paragraph may inherit from the one it was inserted into.
        requests.append({"updateTextStyle": {"range": paragraph, "textStyle": {},
                                             "fields": "bold,italic,link,weightedFontFamily"}})
        style = f"HEADING_{block.level}" if block.kind == "heading" else "NORMAL_TEXT"
        requests.append({"updateParagraphStyle": {"range": paragraph,
                                                  "paragraphStyle": {"namedStyleType": style},
                                                  "fields": "namedStyleType"}})
        if block.kind in ("bullet", "numbered"):
            preset = "BULLET_DISC_CIRCLE_SQUARE" if block.kind == "bullet" else "NUMBERED_DECIMAL_ALPHA_ROMAN"
            requests.append({"createParagraphBullets": {"range": paragraph, "bulletPreset": preset}})
        else:
            requests.append({"deleteParagraphBullets": {"range": paragraph}})
        requests.extend(_style_spans(block.spans, index))
        index += length
    return requests, index


def find_table_at(document: dict, index: int) -> Optional[dict]:
    """The first table that starts at or after `index` in a fetched document."""
    for element in document.get("body", {}).get("content", []):
        if "table" in element and element.get("startIndex", 0) >= index:
            return element
    return None


def table_fill_requests(table_element: dict, rows: List[List[str]]) -> List[dict]:
    """Fill an empty inserted table. Cells are filled last-to-first so earlier indexes stay valid."""
    cells = []
    for r, row in enumerate(table_element["table"]["tableRows"]):
        for c, cell in enumerate(row["tableCells"]):
            start = cell["content"][0]["startIndex"]
            cells.append((start, r, c))
    requests = []
    for start, r, c in sorted(cells, reverse=True):
        raw = rows[r][c] if r < len(rows) and c < len(rows[r]) else ""
        text, spans = parse_inline(raw)
        if not text:
            continue
        requests.append({"insertText": {"location": {"index": start}, "text": text}})
        if r == 0:
            spans = [Span(0, utf16_len(text), bold=True)] + spans
        requests.extend(_style_spans(spans, start))
    return requests


def end_index(document: dict) -> int:
    """Where to insert at the end of the body (just before its final newline)."""
    content = document.get("body", {}).get("content", [])
    return max(1, content[-1]["endIndex"] - 1) if content else 1


# ------------------------------------------------------------------ reading

def _paragraph_text(paragraph: dict) -> str:
    parts = []
    for element in paragraph.get("elements", []):
        run = element.get("textRun")
        if not run:
            continue
        text = run.get("content", "").replace("\n", "")
        style = run.get("textStyle", {})
        if text.strip() and style.get("bold"):
            text = f"**{text}**"
        parts.append(text)
    return "".join(parts).replace("\x0b", "\n").strip()


def doc_to_markdown(document: dict) -> str:
    lines = []
    lists = document.get("lists", {})
    for element in document.get("body", {}).get("content", []):
        if "paragraph" in element:
            paragraph = element["paragraph"]
            text = _paragraph_text(paragraph)
            if not text:
                continue
            style = paragraph.get("paragraphStyle", {}).get("namedStyleType", "")
            if style.startswith("HEADING_"):
                lines.append("#" * int(style.split("_")[1]) + " " + text.replace("**", ""))
            elif style == "TITLE":
                lines.append("# " + text.replace("**", ""))
            elif "bullet" in paragraph:
                list_id = paragraph["bullet"].get("listId")
                glyph = (lists.get(list_id, {}).get("listProperties", {}).get("nestingLevels") or [{}])[0]
                lines.append(("1. " if glyph.get("glyphType", "").startswith(("DECIMAL", "ALPHA", "ROMAN"))
                              else "- ") + text)
            else:
                lines.append(text)
        elif "table" in element:
            rows = []
            for row in element["table"].get("tableRows", []):
                cells = []
                for cell in row.get("tableCells", []):
                    texts = [_paragraph_text(c["paragraph"]) for c in cell.get("content", []) if "paragraph" in c]
                    cells.append(" ".join(t for t in texts if t).replace("|", "\\|"))
                rows.append("| " + " | ".join(cells) + " |")
            if rows:
                width = rows[0].count(" | ") + 1
                rows.insert(1, "|" + "---|" * width)
                lines.append("\n".join(rows))
    return "\n\n".join(lines)
