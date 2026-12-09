"""Keyword search over the same PDF chunks that are in ChromaDB, with SQLite FTS5 and BM25 ranking.

Vector search finds passages with the same meaning; keyword search finds exact words such as
names, numbers and codes ("invoice INV-2041", "clause 14.3") that embeddings often blur.
retrieval.py combines both. The index lives in DATA_DIR/keywords.db and, like the vector store,
every search is filtered by user_id.
"""
import re
import sqlite3
from contextlib import closing
from typing import Iterable, List, Optional, Tuple

from app.config import settings

# Very common words carry no meaning for keyword search; leaving them out keeps BM25 focused.
STOPWORDS = frozenset("""
a about above after again all also am an and any are as at be because been before being below between both
but by can could did do does doing down during each few for from further had has have having he her here
hers him his how i if in into is it its itself just me more most my no nor not now of off on once only or
other our ours out over own same she should so some such than that the their theirs them then there these
they this those through to too under until up very was we were what when where which while who whom why
will with would you your yours tell give show list find explain please say says said much many
""".split())

_WORD = re.compile(r"[\w][\w.\-/]*[\w]|[\w]", re.UNICODE)


def _path():
    return settings.DATA_DIR / "keywords.db"


def _connect() -> sqlite3.Connection:
    settings.DATA_DIR.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(_path(), timeout=30)
    connection.execute(
        "CREATE VIRTUAL TABLE IF NOT EXISTS chunks USING fts5("
        "text, user_id UNINDEXED, document_id UNINDEXED, filename UNINDEXED, page UNINDEXED, "
        "chunk_index UNINDEXED, tokenize='porter unicode61 remove_diacritics 2')")
    return connection


def query_terms(text: str) -> List[str]:
    """The meaningful words of a question, lowercased, without duplicates."""
    terms, seen = [], set()
    for word in _WORD.findall((text or "").lower()):
        for part in re.split(r"[.\-/]", word) if not re.search(r"\d", word) else [word]:
            if part and part not in STOPWORDS and (len(part) > 1 or part.isdigit()) and part not in seen:
                seen.add(part)
                terms.append(part)
    return terms[:30]


def _match_expression(terms: Iterable[str]) -> str:
    # Each term is quoted, so FTS5 operators in the user's text are treated as plain words.
    return " OR ".join('"' + term.replace('"', "") + '"' for term in terms)


def add_chunks(user_id: int, document_id: int, filename: str, chunks: List[Tuple[int, int, str]]) -> None:
    """chunks: (page_number, chunk_index, text), the same as vectorstore.add_chunks."""
    if not chunks:
        return
    with closing(_connect()) as connection, connection:
        connection.executemany(
            "INSERT INTO chunks (text, user_id, document_id, filename, page, chunk_index) VALUES (?, ?, ?, ?, ?, ?)",
            [(text, user_id, document_id, filename, page, index) for page, index, text in chunks])


def delete_document(document_id: int) -> None:
    with closing(_connect()) as connection, connection:
        connection.execute("DELETE FROM chunks WHERE document_id = ?", (document_id,))


def delete_user(user_id: int) -> None:
    with closing(_connect()) as connection, connection:
        connection.execute("DELETE FROM chunks WHERE user_id = ?", (user_id,))


def count() -> int:
    with closing(_connect()) as connection:
        return connection.execute("SELECT count(*) FROM chunks").fetchone()[0]


def search(user_id: int, query: str, k: int, document_ids: Optional[List[int]] = None) -> List[dict]:
    """The user's chunks that best match the words of `query`, best first (BM25)."""
    terms = query_terms(query)
    if not terms:
        return []
    sql = ("SELECT document_id, filename, page, chunk_index, text, bm25(chunks) AS rank FROM chunks "
           "WHERE chunks MATCH ? AND user_id = ?")
    params: list = [_match_expression(terms), user_id]
    if document_ids:
        sql += f" AND document_id IN ({','.join('?' * len(document_ids))})"
        params += [int(d) for d in document_ids]
    sql += " ORDER BY rank LIMIT ?"
    params.append(k)
    with closing(_connect()) as connection:
        rows = connection.execute(sql, params).fetchall()
    return [{"document_id": int(d), "filename": str(f), "page": int(p), "chunk_index": int(i), "text": t,
             "bm25": float(r)} for d, f, p, i, t, r in rows]


def rebuild_from_vectorstore() -> int:
    """Fills an empty keyword index from the chunks already in ChromaDB (PDFs uploaded before
    hybrid search existed). Returns the number of chunks added."""
    from app import vectorstore

    if count():
        return 0
    rows = vectorstore.all_chunks()
    with closing(_connect()) as connection, connection:
        connection.executemany(
            "INSERT INTO chunks (text, user_id, document_id, filename, page, chunk_index) VALUES (?, ?, ?, ?, ?, ?)",
            [(r["text"], r["user_id"], r["document_id"], r["filename"], r["page"], r["chunk_index"]) for r in rows])
    return len(rows)
