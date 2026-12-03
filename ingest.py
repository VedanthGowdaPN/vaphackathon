"""Idempotent Vector RAG document chunker and ChromaDB ingestion pipeline."""

from __future__ import annotations

import argparse
from pathlib import Path
import chromadb

DEFAULT_KB_DIR = Path(__file__).resolve().parent / "knowledge_base"
DEFAULT_DB_DIR = Path(__file__).resolve().parent / "chroma_db"
SUPPORTED_SUFFIXES = {".md", ".txt"}


def chunk_text(text: str, chunk_size: int = 500, overlap: int = 50) -> list[str]:
    """Split text into word-aligned overlapping character chunks."""
    if not isinstance(text, str):
        raise TypeError("text must be a string.")
    if chunk_size <= 0:
        raise ValueError("chunk_size must be positive.")
    if overlap < 0 or overlap >= chunk_size:
        raise ValueError("overlap must satisfy 0 <= overlap < chunk_size.")

    clean = " ".join(text.split())
    if not clean:
        return []
    if len(clean) <= chunk_size:
        return [clean]

    chunks: list[str] = []
    start = 0
    total_len = len(clean)
    while start < total_len:
        end = min(total_len, start + chunk_size)
        if end < total_len:
            boundary = clean.rfind(" ", start + max(1, chunk_size // 2), end)
            if boundary > start:
                end = boundary

        piece = clean[start:end].strip()
        if piece:
            chunks.append(piece)
        if end >= total_len:
            break

        if overlap == 0:
            next_start = end + 1 if clean[end] == " " else end
        else:
            raw_next = max(start + 1, end - overlap)
            if clean[raw_next - 1] != " ":
                word_start = clean.rfind(" ", start, raw_next)
                next_start = word_start + 1 if word_start > start else raw_next
            else:
                next_start = raw_next

        start = max(start + 1, next_start)
    return chunks


def ingest_directory(
    kb_dir: Path = DEFAULT_KB_DIR,
    db_dir: Path = DEFAULT_DB_DIR,
    collection_name: str = "ece_knowledge",
    chunk_size: int = 500,
    overlap: int = 50,
) -> int:
    """Index .md and .txt files from kb_dir into ChromaDB idempotently."""
    kb_path = Path(kb_dir)
    if not kb_path.is_dir():
        raise FileNotFoundError(f"Knowledge base directory not found: {kb_path}")

    db_path = Path(db_dir)
    db_path.mkdir(parents=True, exist_ok=True)

    client = chromadb.PersistentClient(path=str(db_path))
    collection = client.get_or_create_collection(collection_name)

    docs: list[str] = []
    ids: list[str] = []
    metas: list[dict] = []

    for file_path in sorted(kb_path.glob("*")):
        if not file_path.is_file() or file_path.suffix.lower() not in SUPPORTED_SUFFIXES:
            continue
        raw_text = file_path.read_text(encoding="utf-8", errors="replace")
        for idx, chunk in enumerate(chunk_text(raw_text, chunk_size=chunk_size, overlap=overlap)):
            docs.append(chunk)
            ids.append(f"{file_path.name}::chunk_{idx}")
            metas.append({"source": file_path.name, "chunk_index": idx})

    existing_ids = set(collection.get(include=[])["ids"])
    stale_ids = sorted(existing_ids - set(ids))
    if stale_ids:
        collection.delete(ids=stale_ids)

    if docs:
        collection.upsert(documents=docs, ids=ids, metadatas=metas)

    return collection.count()


def main() -> None:
    parser = argparse.ArgumentParser(description="Ingest ECE technical knowledge base into ChromaDB.")
    parser.add_argument("--kb-dir", type=Path, default=DEFAULT_KB_DIR)
    parser.add_argument("--db-dir", type=Path, default=DEFAULT_DB_DIR)
    parser.add_argument("--collection", type=str, default="ece_knowledge")
    parser.add_argument("--chunk-size", type=int, default=500)
    parser.add_argument("--overlap", type=int, default=50)
    args = parser.parse_args()

    total = ingest_directory(
        kb_dir=args.kb_dir,
        db_dir=args.db_dir,
        collection_name=args.collection,
        chunk_size=args.chunk_size,
        overlap=args.overlap,
    )
    print(f"Ingestion complete. Collection '{args.collection}' now holds {total} chunks.")


if __name__ == "__main__":
    main()
