"""Grounded Vector RAG retrieval with out-of-domain rejection and cited synthesis."""

from __future__ import annotations

import argparse
from collections import OrderedDict
import os
import re
import time
from pathlib import Path
import chromadb
import requests
from dotenv import load_dotenv

DEFAULT_DB_DIR = Path(__file__).resolve().parent / "chroma_db"
DEFAULT_GROQ_MODEL = "qwen/qwen3.8-27b"
REFUSAL_MESSAGE = "Insufficient evidence in the indexed knowledge base to answer that question."

_TOKEN_RE = re.compile(r"[a-z0-9_]+")
_SUBTOKEN_RE = re.compile(r"[a-z]+|[0-9]+")
_HTTP_SESSION = requests.Session()
_ENV_LOADED = False
_MAX_CACHE_ENTRIES = 8
_CLIENT_CACHE: OrderedDict[str, tuple[tuple[int, int] | None, chromadb.ClientAPI]] = OrderedDict()

_STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "by", "can", "do", "does",
    "for", "from", "how", "i", "in", "is", "it", "me", "of", "on", "or",
    "should", "tell", "that", "the", "this", "to", "what", "when", "where",
    "which", "who", "why", "with", "would", "you", "your",
}

_GENERIC_RESCUE_TERMS = {
    "current", "high", "limit", "limits", "low", "max", "maximum", "min",
    "minimum", "power", "range", "rate", "rating", "spec", "specs",
    "temperature", "threshold", "thresholds", "use", "value", "voltage",
}


def _sqlite_signature(db_dir: Path) -> tuple[int, int] | None:
    try:
        st = (db_dir / "chroma.sqlite3").stat()
        return (st.st_ino, st.st_ctime_ns)
    except OSError:
        return None


def _get_client(db_path_str: str) -> chromadb.ClientAPI:
    db_path = Path(db_path_str)
    sig = _sqlite_signature(db_path)
    cached = _CLIENT_CACHE.get(db_path_str)
    if cached is not None and cached[0] == sig and sig is not None:
        _CLIENT_CACHE.move_to_end(db_path_str)
        return cached[1]
    if len(_CLIENT_CACHE) >= _MAX_CACHE_ENTRIES:
        _CLIENT_CACHE.popitem(last=False)
    client = chromadb.PersistentClient(path=db_path_str)
    _CLIENT_CACHE[db_path_str] = (_sqlite_signature(db_path), client)
    return client


def _extract_keywords(text: str) -> set[str]:
    expanded: set[str] = set()
    for tok in _TOKEN_RE.findall(text.lower()):
        if len(tok) >= 2 and tok not in _STOPWORDS:
            expanded.add(tok)
            for sub in _SUBTOKEN_RE.findall(tok):
                if len(sub) >= 2 and sub not in _STOPWORDS:
                    expanded.add(sub)
    return expanded


def retrieve_context(
    question: str,
    db_dir: Path = DEFAULT_DB_DIR,
    top_k: int = 3,
    max_distance: float = 1.55,
    collection_name: str = "ece_knowledge",
) -> list[dict]:
    """Retrieve relevant ChromaDB chunks within max_distance, filtering out-of-domain queries."""
    if not isinstance(question, str) or not question.strip():
        return []
    if top_k <= 0:
        raise ValueError("top_k must be positive.")

    db_path = Path(db_dir).resolve()
    if not db_path.exists():
        return []

    client = _get_client(str(db_path))
    collection = client.get_or_create_collection(collection_name)
    total = collection.count()
    if total == 0:
        return []

    res = collection.query(
        query_texts=[question.strip()],
        n_results=min(top_k, total),
        include=["documents", "metadatas", "distances"],
    )

    q_keywords = _extract_keywords(question)
    q_specific = q_keywords - _GENERIC_RESCUE_TERMS
    hits: list[dict] = []
    for doc, meta, dist in zip(res["documents"][0], res["metadatas"][0], res["distances"][0]):
        dist_val = float(dist)
        if dist_val > max_distance:
            continue
        doc_keywords = _extract_keywords(doc) | _extract_keywords(meta.get("source", ""))
        # Strong semantic matches (<= 1.35) pass even for paraphrased queries with no lexical overlap;
        # borderline matches (1.35..max_distance) must share at least one non-generic keyword.
        if dist_val > 1.35 and q_specific and not (q_specific & doc_keywords):
            continue
        if dist_val > 1.35 and not q_specific and q_keywords and not (q_keywords & doc_keywords):
            continue
        hits.append({
            "source": meta.get("source", "unknown"),
            "distance": round(dist_val, 4),
            "text": doc,
        })
    return hits


def _load_env_once() -> None:
    global _ENV_LOADED
    if not _ENV_LOADED:
        load_dotenv()
        _ENV_LOADED = True


def _format_mock_answer(chunks: list[dict]) -> str:
    citations = ", ".join(f"[{src}]" for src in dict.fromkeys(c["source"] for c in chunks))
    evidence = "\n".join(f"[{c['source']}]: {c['text']}" for c in chunks)
    top_dist = chunks[0].get("distance", "n/a")
    return f"Grounded Answer (sources: {citations}, top_dist={top_dist}):\n{evidence}"


def synthesize_answer(question: str, chunks: list[dict], mock_llm: bool = False) -> str:
    """Generate a strictly grounded answer citing [source] filenames, or refuse if ungrounded."""
    if not isinstance(question, str) or not question.strip() or not chunks:
        return REFUSAL_MESSAGE

    if mock_llm:
        return _format_mock_answer(chunks)

    _load_env_once()
    api_key = os.environ.get("GROQ_API_KEY", "").strip()
    if not api_key or api_key == "gsk_replace_with_your_real_key":
        return _format_mock_answer(chunks)

    context_block = "\n\n".join(
        f"[{c['source']}] (dist={c.get('distance', 'n/a')}): {c['text']}" for c in chunks
    )

    model = os.environ.get("GROQ_MODEL", DEFAULT_GROQ_MODEL).strip() or DEFAULT_GROQ_MODEL
    payload = {
        "model": model,
        "messages": [
            {
                "role": "system",
                "content": (
                    "Answer strictly using ONLY the provided technical context chunks. "
                    "Cite every supporting source filename in brackets, e.g. [irf540n_mosfet.md]. "
                    f"If the context does not directly support answering the question, reply exactly: '{REFUSAL_MESSAGE}'"
                ),
            },
            {"role": "user", "content": f"Context:\n{context_block}\n\nQuestion: {question}"},
        ],
        "temperature": 0.1,
        "max_tokens": 350,
    }
    if "qwen" in model.lower():
        payload["reasoning_effort"] = "none"

    resp = None
    for attempt in range(4):
        resp = _HTTP_SESSION.post(
            "https://api.groq.com/openai/v1/chat/completions",
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
            json=payload,
            timeout=25,
        )
        if resp.status_code not in (400, 429) or attempt == 3:
            break
        wait_s = min(float(resp.headers.get("Retry-After", 4 * (attempt + 1))), 25.0) if resp.status_code == 429 else 1.0
        time.sleep(wait_s)
    resp.raise_for_status()
    return resp.json()["choices"][0]["message"]["content"].strip()


def main() -> None:
    parser = argparse.ArgumentParser(description="Query grounded ECE Vector RAG pipeline.")
    parser.add_argument("question", type=str)
    parser.add_argument("--db-dir", type=Path, default=DEFAULT_DB_DIR)
    parser.add_argument("--top-k", type=int, default=3)
    parser.add_argument("--max-distance", type=float, default=1.55)
    parser.add_argument("--mock-llm", action="store_true")
    args = parser.parse_args()

    chunks = retrieve_context(
        args.question,
        db_dir=args.db_dir,
        top_k=args.top_k,
        max_distance=args.max_distance,
    )
    print(f"Retrieved {len(chunks)} chunks:")
    for chunk in chunks:
        print(f" - [{chunk['source']}] dist={chunk['distance']}")
    print("\n" + synthesize_answer(args.question, chunks, mock_llm=args.mock_llm))


if __name__ == "__main__":
    main()
