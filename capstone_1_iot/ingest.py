"""Capstone 1 (IoT Fleet): Save domain rules to ChromaDB safely."""

from __future__ import annotations

from collections import OrderedDict
from pathlib import Path
import chromadb

BASE_DIR = Path(__file__).resolve().parent
_MAX_CACHE_ENTRIES = 8
_BATCH_SIZE = 256
_CLIENT_CACHE: OrderedDict[str, tuple[tuple[int, int] | None, chromadb.ClientAPI]] = OrderedDict()
_INGEST_MANIFEST: OrderedDict[tuple[str, str], tuple[tuple[tuple[str, int, int], ...], tuple[int, int, int, int] | None, int]] = OrderedDict()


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


def _batched_upsert(col, docs: list[str], ids: list[str], metas: list[dict]) -> None:
    for start in range(0, len(ids), _BATCH_SIZE):
        end = start + _BATCH_SIZE
        col.upsert(documents=docs[start:end], ids=ids[start:end], metadatas=metas[start:end])


def _batched_delete(col, ids: list[str]) -> None:
    for start in range(0, len(ids), _BATCH_SIZE):
        col.delete(ids=ids[start : start + _BATCH_SIZE])


def ingest_domain_kb(data_dir: Path | str | None = None, db_dir: Path | str | None = None) -> int:
    data_path = (Path(data_dir) if data_dir is not None else (BASE_DIR / "data")).resolve()
    db_path = (Path(db_dir) if db_dir is not None else (BASE_DIR / "capstone_memory")).resolve()
    db_path.mkdir(parents=True, exist_ok=True)

    md_files: list[Path] = []
    file_sig_items: list[tuple[str, int, int]] = []
    if data_path.is_dir():
        for p in sorted(data_path.glob("*.md")):
            if not p.is_file():
                continue
            st = p.stat()
            md_files.append(p)
            file_sig_items.append((p.name, st.st_mtime_ns, st.st_size))

    file_sig = tuple(file_sig_items)
    sqlite_state = _sqlite_content_state(db_path)
    manifest_key = (str(data_path), str(db_path))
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
    col = client.get_or_create_collection("iot_specs")

    docs: list[str] = []
    ids: list[str] = []
    metas: list[dict] = []
    for p in md_files:
        text = p.read_text(encoding="utf-8-sig", errors="replace")
        source_meta = {"source": p.name}
        for i, line in enumerate(text.splitlines()):
            clean = line.strip()
            if len(clean) > 10:
                docs.append(clean)
                ids.append(f"{p.name}::{i}")
                metas.append(source_meta)

    existing = col.get(include=["documents"])
    existing_ids = existing.get("ids") or []
    existing_docs = existing.get("documents") or []
    existing_map = dict(zip(existing_ids, existing_docs))

    current_ids = set(ids)
    stale_ids = [doc_id for doc_id in existing_map if doc_id not in current_ids]
    if stale_ids:
        _batched_delete(col, stale_ids)

    changed_indices = [
        i for i, (doc_id, doc) in enumerate(zip(ids, docs)) if existing_map.get(doc_id) != doc
    ]
    if changed_indices:
        _batched_upsert(
            col,
            [docs[i] for i in changed_indices],
            [ids[i] for i in changed_indices],
            [metas[i] for i in changed_indices],
        )

    total = len(ids) if not stale_ids and not changed_indices and len(existing_map) == len(ids) else col.count()
    if len(_INGEST_MANIFEST) >= _MAX_CACHE_ENTRIES:
        _INGEST_MANIFEST.popitem(last=False)
    _INGEST_MANIFEST[manifest_key] = (file_sig, _sqlite_content_state(db_path), total)
    return total


if __name__ == "__main__":
    print(f"Indexed {ingest_domain_kb()} IoT spec rules.")
