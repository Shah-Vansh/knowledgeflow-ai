"""ChromaDB: the chunks of every PDF with their embeddings.

One collection holds everyone's chunks; every query is filtered by user_id, so a user
only ever searches their own PDFs. Embeddings come from Chroma's built-in
all-MiniLM-L6-v2 model (ONNX, runs locally; downloaded once on first use).
"""
from dataclasses import dataclass
from typing import List, Optional

from app.config import settings

COLLECTION = "pdf_chunks"

_client = None
_collection = None
_embedding_function = None


@dataclass
class Passage:
    document_id: int
    filename: str
    page: int
    chunk_index: int
    text: str
    distance: Optional[float] = None      # cosine distance from the question; None when found only by keywords
    score: Optional[float] = None         # reranker relevance score, when the reranker ran


def set_embedding_function(function) -> None:
    """Tests use a small deterministic embedding instead of downloading the model."""
    global _embedding_function, _collection, _client
    _embedding_function = function
    _collection = _client = None


def reset() -> None:
    global _collection, _client
    _collection = _client = None


def _get_collection():
    global _client, _collection
    if _collection is None:
        import chromadb
        from chromadb.config import Settings as ChromaSettings

        function = _embedding_function
        if function is None:
            from chromadb.utils.embedding_functions import DefaultEmbeddingFunction
            function = DefaultEmbeddingFunction()
        _client = chromadb.PersistentClient(
            path=str(settings.DATA_DIR / "chroma"),
            settings=ChromaSettings(anonymized_telemetry=False),
        )
        _collection = _client.get_or_create_collection(
            COLLECTION, embedding_function=function, metadata={"hnsw:space": "cosine"},
        )
    return _collection


def add_chunks(user_id: int, document_id: int, filename: str, chunks: List[tuple]) -> None:
    """chunks: (page_number, chunk_index, text)."""
    if not chunks:
        return
    collection = _get_collection()
    batch = 64
    for start in range(0, len(chunks), batch):
        part = chunks[start:start + batch]
        collection.add(
            ids=[f"{document_id}-{index}" for _page, index, _text in part],
            documents=[text for _page, _index, text in part],
            metadatas=[{"user_id": user_id, "document_id": document_id, "filename": filename,
                        "page": page, "chunk_index": index} for page, index, _text in part],
        )


def delete_document(document_id: int) -> None:
    _get_collection().delete(where={"document_id": document_id})


def delete_user(user_id: int) -> None:
    _get_collection().delete(where={"user_id": user_id})


def all_chunks() -> List[dict]:
    """Every stored chunk with its metadata (used to build the keyword index)."""
    collection = _get_collection()
    rows, offset, batch = [], 0, 1000
    while True:
        part = collection.get(include=["documents", "metadatas"], limit=batch, offset=offset)
        for text, meta in zip(part["documents"], part["metadatas"]):
            rows.append({"text": text, "user_id": int(meta["user_id"]), "document_id": int(meta["document_id"]),
                         "filename": str(meta["filename"]), "page": int(meta["page"]),
                         "chunk_index": int(meta["chunk_index"])})
        if len(part["ids"]) < batch:
            return rows
        offset += batch


def search(user_id: int, query: str, k: int, document_ids: Optional[List[int]] = None) -> List[Passage]:
    """The user's closest chunks to `query`, optionally only from `document_ids`."""
    where = {"user_id": user_id}
    if document_ids:
        where = {"$and": [{"user_id": user_id}, {"document_id": {"$in": list(document_ids)}}]}
    collection = _get_collection()
    result = collection.query(query_texts=[query], n_results=k, where=where,
                              include=["documents", "metadatas", "distances"])
    passages = []
    for text, meta, distance in zip(result["documents"][0], result["metadatas"][0], result["distances"][0]):
        if meta.get("user_id") != user_id:      # defence in depth: never return another user's chunk
            continue
        passages.append(Passage(document_id=int(meta["document_id"]), filename=str(meta["filename"]),
                                page=int(meta["page"]), chunk_index=int(meta["chunk_index"]),
                                text=text, distance=float(distance)))
    return passages
