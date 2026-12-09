"""Finding the best PDF passages for a question.

1. Hybrid search: vector search (same meaning) and keyword search (same words, BM25) each
   return their top candidates; Reciprocal Rank Fusion merges the two lists.
2. Reranking: a small cross-encoder model reads the question together with each of the best
   RETRIEVAL_CANDIDATES and scores how well the passage answers it. The best TOP_K are kept;
   weak ones (low score and not close in meaning) are dropped.

Without the reranker (turned off, or its model can't load) the fused order is used, keeping
only passages that are close in meaning or share enough of the question's words.
"""
import logging
import math
from typing import Dict, List, Optional, Tuple

from app import keyword_index, vectorstore
from app.config import settings
from app.vectorstore import Passage

logger = logging.getLogger(__name__)
RRF_K = 60            # the usual constant for Reciprocal Rank Fusion
SEARCH_DEPTH = 20     # candidates each search returns before fusion


# ------------------------------------------------------------------ reranker

class CrossEncoderReranker:
    """A cross-encoder from fastembed (ONNX, runs locally; the model is downloaded once)."""

    def __init__(self, model_name: str, cache_dir=None):
        from fastembed.rerank.cross_encoder import TextCrossEncoder

        self.model_name = model_name
        self.model = TextCrossEncoder(model_name=model_name, cache_dir=str(cache_dir or settings.DATA_DIR / "models"))

    def score(self, query: str, texts: List[str]) -> List[float]:
        return [float(s) for s in self.model.rerank(query, texts)]


_UNSET = object()
_reranker = _UNSET


def set_reranker(reranker) -> None:
    """Tests (and the evaluation script) choose the reranker; None turns it off."""
    global _reranker
    _reranker = reranker


def get_reranker():
    global _reranker
    if _reranker is _UNSET:
        _reranker = None
        if settings.RERANKER_MODEL:
            try:
                _reranker = CrossEncoderReranker(settings.RERANKER_MODEL)
            except Exception:
                logger.exception("The reranker model could not be loaded; answers use hybrid search only")
    return _reranker


def warm_up() -> None:
    """Loads the reranker and fills the keyword index for PDFs uploaded before it existed."""
    try:
        added = keyword_index.rebuild_from_vectorstore()
        if added:
            logger.info("Keyword index built for %d existing chunks", added)
    except Exception:
        logger.exception("Building the keyword index failed")
    get_reranker()


# ------------------------------------------------------------------ search

def _key(document_id: int, chunk_index: int) -> Tuple[int, int]:
    return document_id, chunk_index


def hybrid_candidates(user_id: int, query: str, n: int,
                      document_ids: Optional[List[int]] = None) -> List[Passage]:
    """Vector and keyword results merged by Reciprocal Rank Fusion; the best n, best first.
    Each search looks at more candidates (SEARCH_DEPTH) than are returned; that part is cheap."""
    depth = max(SEARCH_DEPTH, n)
    vector = vectorstore.search(user_id, query, depth, document_ids=document_ids)
    if settings.RETRIEVAL_MODE == "vector":
        return vector[:n]
    keyword = keyword_index.search(user_id, query, depth, document_ids=document_ids)
    fused: Dict[tuple, float] = {}
    passages: Dict[tuple, Passage] = {}
    for rank, passage in enumerate(vector):
        key = _key(passage.document_id, passage.chunk_index)
        fused[key] = fused.get(key, 0.0) + 1.0 / (RRF_K + rank + 1)
        passages[key] = passage
    for rank, row in enumerate(keyword):
        key = _key(row["document_id"], row["chunk_index"])
        fused[key] = fused.get(key, 0.0) + 1.0 / (RRF_K + rank + 1)
        passages.setdefault(key, Passage(document_id=row["document_id"], filename=row["filename"], page=row["page"],
                                         chunk_index=row["chunk_index"], text=row["text"], distance=None))
    order = sorted(fused, key=lambda key: fused[key], reverse=True)
    return [passages[key] for key in order[:n]]


def _shares_enough_words(query: str, text: str) -> bool:
    terms = keyword_index.query_terms(query)
    if not terms:
        return False
    lowered = text.lower()
    found = sum(1 for term in terms if term in lowered)
    needed = 1 if len(terms) == 1 else max(2, math.ceil(len(terms) / 2))    # at least half of the key words
    return found >= needed


def search(user_id: int, query: str, k: int, document_ids: Optional[List[int]] = None,
           strict: bool = True) -> List[Passage]:
    """The k best passages for `query`. With strict=True (no attachments) weak matches are dropped;
    with attachments the user chose the PDFs, so their best passages are kept even if weak."""
    candidates = hybrid_candidates(user_id, query, max(settings.RETRIEVAL_CANDIDATES, k), document_ids)
    if not candidates:
        return []
    reranker = get_reranker()
    if reranker is not None:
        try:
            scores = reranker.score(query, [p.text for p in candidates])
        except Exception:
            logger.exception("Reranking failed; using the hybrid order")
        else:
            for passage, score in zip(candidates, scores):
                passage.score = score
            candidates.sort(key=lambda p: p.score, reverse=True)
            if strict:
                # The reranker is very good at ordering but scores some heavily reworded questions
                # low, so a passage that is very close in meaning is kept too.
                candidates = [p for p in candidates if p.score >= settings.RERANK_MIN_SCORE
                              or (p.distance is not None and p.distance <= settings.CLOSE_DISTANCE)]
            return candidates[:k]
    if strict and settings.RETRIEVAL_MODE == "vector":           # the original vector-only behaviour
        candidates = [p for p in candidates if p.distance is not None and p.distance <= settings.MAX_DISTANCE]
    elif strict:
        # close in meaning, or sharing the question's key words (names and codes embeddings often miss)
        candidates = [p for p in candidates
                      if (p.distance is not None and p.distance <= settings.MAX_DISTANCE)
                      or _shares_enough_words(query, p.text)]
    return candidates[:k]
