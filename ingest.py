"""Idempotent Vector RAG document chunker and ChromaDB ingestion pipeline."""

from __future__ import annotations

import argparse
from collections import OrderedDict
from pathlib import Path
import chromadb

DEFAULT_KB_DIR = Path(__file__).resolve().parent / "knowledge_base"
DEFAULT_DB_DIR = Path(__file__).resolve().parent / "chroma_db"
SUPPORTED_SUFFIXES = {".md", ".txt"}
_MAX_CACHE_ENTRIES = 8
_BATCH_SIZE = 256
_CLIENT_CACHE: OrderedDict[str, tuple[tuple[int, int] | None, chromadb.ClientAPI]] = OrderedDict()
_INGEST_MANIFEST: OrderedDict[
    tuple[str, str, str, int, int],
    tuple[tuple[tuple[str, int, int], ...], tuple[int, int, int, int] | None, int],
] = OrderedDict()


def _sqlite_signature(db_dir: Path) -> tuple[int, int] | None:
    try:
        st = (db_dir / "chroma.sqlite3").stat()
        return (st.st_ino, st.st_ctime_ns)
    except OSError:
        return None


def _sqlite_content_state(db_dir: Path) -> tuple[int, int, int, int] | None:
    try:
        st = (db_dir / "chroma.sqlite3").stat()
        return (st.st_ino, st.st_ctime_ns, st.st_mtime_ns, st.st_size)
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


def _validate_chunk_params(chunk_size: int, overlap: int) -> None:
    if isinstance(chunk_size, bool) or not isinstance(chunk_size, int) or chunk_size <= 0:
        raise ValueError("chunk_size must be a positive integer.")
    if isinstance(overlap, bool) or not isinstance(overlap, int) or overlap < 0 or overlap >= chunk_size:
        raise ValueError("overlap must satisfy 0 <= overlap < chunk_size.")


def chunk_text(text: str, chunk_size: int = 500, overlap: int = 50) -> list[str]:
    """Split text into word-aligned overlapping character chunks."""
    if not isinstance(text, str):
        raise TypeError("text must be a string.")
    _validate_chunk_params(chunk_size, overlap)

    clean = " ".join(text.split())
    if not clean:
        return []
    if len(clean) <= chunk_size:
        return [clean]

    chunks: list[str] = []
    start = 0
    total_len = len(clean)
    half_chunk = max(1, chunk_size // 2)
    while start < total_len:
        end = min(total_len, start + chunk_size)
        if end < total_len:
            boundary = clean.rfind(" ", start + half_chunk, end)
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


def _batched_upsert(collection, docs: list[str], ids: list[str], metas: list[dict]) -> None:
    for start in range(0, len(ids), _BATCH_SIZE):
        end = start + _BATCH_SIZE
        collection.upsert(documents=docs[start:end], ids=ids[start:end], metadatas=metas[start:end])


def _batched_delete(collection, ids: list[str]) -> None:
    for start in range(0, len(ids), _BATCH_SIZE):
        collection.delete(ids=ids[start : start + _BATCH_SIZE])


def ingest_directory(
    kb_dir: Path | str = DEFAULT_KB_DIR,
    db_dir: Path | str = DEFAULT_DB_DIR,
    collection_name: str = "ece_knowledge",
    chunk_size: int = 500,
    overlap: int = 50,
) -> int:
    """Index .md and .txt files from kb_dir into ChromaDB idempotently."""
    _validate_chunk_params(chunk_size, overlap)
    kb_path = Path(kb_dir).resolve()
    if not kb_path.is_dir():
        raise FileNotFoundError(f"Knowledge base directory not found: {kb_path}")

    db_path = Path(db_dir).resolve()
    db_path.mkdir(parents=True, exist_ok=True)

    kb_files: list[Path] = []
    file_sig_items: list[tuple[str, int, int]] = []
    for file_path in sorted(kb_path.glob("*")):
        if not file_path.is_file() or file_path.suffix.lower() not in SUPPORTED_SUFFIXES:
            continue
        st = file_path.stat()
        kb_files.append(file_path)
        file_sig_items.append((file_path.name, st.st_mtime_ns, st.st_size))

    file_sig = tuple(file_sig_items)
    sqlite_state = _sqlite_content_state(db_path)
    manifest_key = (str(kb_path), str(db_path), collection_name, chunk_size, overlap)
    cached_manifest = _INGEST_MANIFEST.get(manifest_key)
    if (
        cached_manifest is not None
        and cached_manifest[0] == file_sig
        and cached_manifest[1] == sqlite_state
        and sqlite_state is not None
    ):
        _INGEST_MANIFEST.move_to_end(manifest_key)
        return cached_manifest[2]

    client = _get_client(str(db_path))
    collection = client.get_or_create_collection(collection_name)

    docs: list[str] = []
    ids: list[str] = []
    metas: list[dict] = []

    for file_path in kb_files:
        raw_text = file_path.read_text(encoding="utf-8-sig", errors="replace")
        for idx, chunk in enumerate(chunk_text(raw_text, chunk_size=chunk_size, overlap=overlap)):
            docs.append(chunk)
            ids.append(f"{file_path.name}::chunk_{idx}")
            metas.append({"source": file_path.name, "chunk_index": idx})

    existing = collection.get(include=["documents"])
    existing_ids = existing.get("ids") or []
    existing_docs = existing.get("documents") or []
    existing_map = dict(zip(existing_ids, existing_docs))

    current_ids = set(ids)
    stale_ids = [doc_id for doc_id in existing_map if doc_id not in current_ids]
    if stale_ids:
        _batched_delete(collection, stale_ids)

    changed_indices = [
        i for i, (doc_id, doc) in enumerate(zip(ids, docs)) if existing_map.get(doc_id) != doc
    ]
    if changed_indices:
        _batched_upsert(
            collection,
            [docs[i] for i in changed_indices],
            [ids[i] for i in changed_indices],
            [metas[i] for i in changed_indices],
        )

    total = len(ids) if not stale_ids and not changed_indices and len(existing_map) == len(ids) else collection.count()
    if len(_INGEST_MANIFEST) >= _MAX_CACHE_ENTRIES:
        _INGEST_MANIFEST.popitem(last=False)
    _INGEST_MANIFEST[manifest_key] = (file_sig, _sqlite_content_state(db_path), total)
    return total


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
