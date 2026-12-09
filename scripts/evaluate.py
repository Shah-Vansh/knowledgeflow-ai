"""Retrieval evaluation: how often does search find the page that holds the answer?

    python -m scripts.evaluate                 # compares vector, hybrid and hybrid + reranker
    python -m scripts.evaluate --answers       # also asks the LLM (needs GROQ_API_KEY) and checks the answers

It builds PDFs from eval/corpus/*.txt in a temporary folder (your own data is not touched), indexes
them like an upload, then runs every question in eval/questions.jsonl through each search mode.

Measures (k = TOP_K passages, after the same filtering the app uses):
  Hit@1   the right file and page is the first passage
  Hit@k   the right file and page is among the passages given to the LLM
  MRR     mean reciprocal rank of the right page (1 = always first)
  No-answer  share of unanswerable questions where nothing was found (higher is better: no noise
             is given to the LLM, so it says it doesn't know instead of guessing)
"""
import argparse
import json
import os
import re
import statistics
import sys
import tempfile
import time
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EVAL_DIR = ROOT / "eval"
PAGE_BREAK = "<<<PAGE>>>"
MODES = {
    "vector": ("vector", False),          # name: (RETRIEVAL_MODE, reranker on)
    "hybrid": ("hybrid", False),
    "hybrid+rerank": ("hybrid", True),
}


def build_pdfs(folder: Path) -> list:
    import pymupdf

    paths = []
    for source in sorted((EVAL_DIR / "corpus").glob("*.txt")):
        doc = pymupdf.open()
        for page_text in source.read_text(encoding="utf-8").split(PAGE_BREAK):
            page = doc.new_page()
            if page.insert_textbox(pymupdf.Rect(50, 50, 545, 800), page_text.strip(), fontsize=10) < 0:
                raise SystemExit(f"{source.name}: a page has too much text to fit")
        path = folder / f"{source.stem}.pdf"
        doc.save(path)
        doc.close()
        paths.append(path)
    return paths


def index(paths: list, user_id: int) -> int:
    from app import keyword_index, vectorstore
    from app.pdfs import chunk_pages, read_pdf

    total = 0
    for document_id, path in enumerate(paths, start=1):
        chunks = chunk_pages(read_pdf(str(path)).pages)
        vectorstore.add_chunks(user_id, document_id, path.name, chunks)
        keyword_index.add_chunks(user_id, document_id, path.name, chunks)
        total += len(chunks)
    return total


def load_questions() -> list:
    lines = (EVAL_DIR / "questions.jsonl").read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines if line.strip()]


def evaluate_mode(questions: list, user_id: int, k: int) -> dict:
    from app import retrieval

    answerable = [q for q in questions if q["type"] != "unanswerable"]
    unanswerable = [q for q in questions if q["type"] == "unanswerable"]
    ranks, timings, rows, empty = {}, [], [], 0
    for q in questions:
        started = time.perf_counter()
        passages = retrieval.search(user_id, q["question"], k, strict=True)
        timings.append((time.perf_counter() - started) * 1000)
        if q["type"] == "unanswerable":
            empty += not passages
            rows.append({"id": q["id"], "found": len(passages)})
            continue
        rank = next((i + 1 for i, p in enumerate(passages) if p.filename == q["file"] and p.page == q["page"]), None)
        ranks[q["id"]] = rank
        rows.append({"id": q["id"], "rank": rank, "top": [f"{p.filename} p.{p.page}" for p in passages[:3]]})

    def share(items, test):
        return sum(1 for item in items if test(item)) / max(1, len(items))

    by_type = {}
    for kind in sorted({q["type"] for q in answerable}):
        group = [q["id"] for q in answerable if q["type"] == kind]
        by_type[kind] = share(group, lambda i: ranks[i] is not None)
    return {
        "hit@1": share(answerable, lambda q: ranks[q["id"]] == 1),
        "hit@k": share(answerable, lambda q: ranks[q["id"]] is not None),
        "mrr": statistics.mean(1 / ranks[q["id"]] if ranks[q["id"]] else 0 for q in answerable),
        "hit@k_by_type": by_type,
        "no_answer": empty / max(1, len(unanswerable)),
        "ms_per_question": statistics.mean(timings),
        "rows": rows,
    }


def normalise(text: str) -> str:
    """Lowercase plain text: Unicode forms unified (subscript 2 -> 2), curly quotes and special
    dashes made plain, dashes as spaces, and digit groups joined ("21 500" and "21,500" -> "21500")."""
    text = unicodedata.normalize("NFKC", text or "").lower()
    text = text.replace("\u2019", "'").replace("\u2018", "'")
    for dash in ("\u2010", "\u2011", "\u2012", "\u2013", "\u2014", "\u2212", "-"):
        text = text.replace(dash, " ")
    text = text.replace(",", "")
    return re.sub(r"(?<=\d) (?=\d{3}\b)", "", text)


def check_answers(questions: list, user_id: int, k: int) -> dict:
    """Asks the real LLM with the retrieved passages, like the chat does, and checks the answers."""
    from app import retrieval
    from app.chat_engine import SYSTEM_PROMPT, _context_block
    from app.llm import get_llm

    llm, correct, results = get_llm(), 0, []
    refusal_words = ("not ", "no information", "doesn't", "does not", "don't", "can't", "cannot", "isn't",
                     "couldn't", "could not")
    for q in questions:
        passages = retrieval.search(user_id, q["question"], k, strict=True)
        context = _context_block(passages, [])
        user_turn = f"{context}\n\nQuestion: {q['question']}" if context else q["question"]
        try:
            reply = llm.chat([{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": user_turn}],
                             purpose="evaluate").content or ""
        except Exception as exc:
            if "RateLimit" in str(exc):               # the LLM provider's quota is used up: stop, don't guess
                print(f"  stopped after {len(results)} questions: the LLM rate limit was reached; try again later")
                break
            reply = f"(error: {exc})"                 # other errors count as wrong; the run goes on
        text = normalise(reply)
        if q["type"] == "unanswerable":
            ok = any(word in text for word in refusal_words)
        else:
            ok = all(normalise(part) in text for part in q["answer_contains"])
        correct += ok
        results.append({"id": q["id"], "ok": ok, "answer": reply[:300]})
    return {"correct": correct / max(1, len(results)), "answered": len(results), "rows": results}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--modes", default=",".join(MODES), help="comma-separated: " + ", ".join(MODES))
    parser.add_argument("--answers", action="store_true", help="also ask the LLM and check its answers (every mode)")
    parser.add_argument("--details", action="store_true", help="print every question that missed")
    parser.add_argument("--json", help="write the full results to this file")
    args = parser.parse_args()

    for stream in (sys.stdout, sys.stderr):      # characters the console can't show become "?"
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    os.environ["RETRIEVAL_WARM_UP"] = "false"
    sys.path.insert(0, str(ROOT))
    from app import retrieval, vectorstore
    from app.config import settings

    work = Path(tempfile.mkdtemp(prefix="kf-eval-"))
    models = settings.DATA_DIR / "models"            # reuse the downloaded reranker model
    settings.DATA_DIR = work
    vectorstore.reset()
    user_id, k = 1, settings.TOP_K
    questions = load_questions()
    print(f"Building and indexing {len(list((EVAL_DIR / 'corpus').glob('*.txt')))} PDFs...")
    chunks = index(build_pdfs(work), user_id)
    print(f"{chunks} chunks, {len(questions)} questions "
          f"({sum(q['type'] == 'unanswerable' for q in questions)} unanswerable), k = {k}\n")

    reranker = None
    results = {}
    for name in [m.strip() for m in args.modes.split(",") if m.strip()]:
        mode, use_reranker = MODES[name]
        settings.RETRIEVAL_MODE = mode
        if use_reranker and reranker is None:
            reranker = retrieval.CrossEncoderReranker(settings.RERANKER_MODEL, cache_dir=models)
        retrieval.set_reranker(reranker if use_reranker else None)
        results[name] = evaluate_mode(questions, user_id, k)

    print(f"{'mode':<15}{'Hit@1':>8}{'Hit@k':>8}{'MRR':>8}{'No-answer':>11}{'ms/q':>8}   Hit@k by type")
    for name, r in results.items():
        types = "  ".join(f"{kind} {value:.0%}" for kind, value in r["hit@k_by_type"].items())
        print(f"{name:<15}{r['hit@1']:>8.0%}{r['hit@k']:>8.0%}{r['mrr']:>8.2f}{r['no_answer']:>11.0%}"
              f"{r['ms_per_question']:>8.0f}   {types}")

    if args.details:
        for name, r in results.items():
            misses = [row for row in r["rows"] if row.get("rank", 1) is None or row.get("found")]
            print(f"\n{name}: misses and noisy no-answer questions")
            for row in misses:
                print("  ", row)

    if args.answers:
        print("\nLLM answers correct (the answer contains the expected facts; unanswerable = says it doesn't know):")
        for name in results:
            mode, use_reranker = MODES[name]
            settings.RETRIEVAL_MODE = mode
            retrieval.set_reranker(reranker if use_reranker else None)
            answers = check_answers(questions, user_id, k)
            results[name]["answers"] = answers
            print(f"  {name:<15}{answers['correct']:>6.0%}   ({answers['answered']} of {len(questions)} questions)")
            if args.details:
                for row in answers["rows"]:
                    if not row["ok"]:
                        print("      wrong:", row["id"], "-", row["answer"][:160].replace("\n", " "))

    if args.json:
        Path(args.json).write_text(json.dumps(results, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
