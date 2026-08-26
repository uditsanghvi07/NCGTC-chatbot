"""Embed chunks with OpenAI; Chroma blue-green when possible, else SQLite KB fallback."""

from __future__ import annotations

import json
import logging
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

from config import (
    CHROMA_DIR,
    COLLECTION_BUILDING,
    COLLECTION_NAME,
    COLLECTION_OLD,
    EMBED_BATCH_SIZE,
    EMBEDDING_MODEL,
    OPENAI_API_KEY,
)
from ingestion import sqlite_kb
from ingestion.chunker import chunk_units

logger = logging.getLogger("ncgtc.ingest.embedder")

_WORKER = Path(__file__).with_name("_chroma_ingest_worker.py")


class EmbeddingError(RuntimeError):
    pass


def require_openai_api_key() -> str:
    key = (OPENAI_API_KEY or os.getenv("OPENAI_API_KEY") or "").strip()
    if not key:
        raise EmbeddingError(
            "OPENAI_API_KEY is missing. Copy .env.example to .env and set OPENAI_API_KEY."
        )
    return key


def get_embeddings():
    from langchain_openai import OpenAIEmbeddings

    require_openai_api_key()
    return OpenAIEmbeddings(model=EMBEDDING_MODEL)


def get_vectorstore(embeddings=None):
    """Open the active knowledge-base collection (read path for the API)."""
    from langchain_chroma import Chroma

    CHROMA_DIR.mkdir(parents=True, exist_ok=True)
    emb = embeddings or get_embeddings()
    return Chroma(
        collection_name=COLLECTION_NAME,
        embedding_function=emb,
        persist_directory=str(CHROMA_DIR),
    )


def _run_worker(payload: dict[str, Any], *, timeout: int = 600) -> dict[str, Any]:
    with tempfile.TemporaryDirectory() as tmp:
        payload_path = Path(tmp) / "payload.json"
        payload_path.write_text(json.dumps(payload), encoding="utf-8")
        completed = subprocess.run(
            [sys.executable, str(_WORKER), str(payload_path)],
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    stdout = completed.stdout or ""
    if completed.returncode != 0 or "CHROMA_OK" not in stdout:
        raise EmbeddingError(
            f"Chroma ingest worker failed (code={completed.returncode}): "
            f"{(completed.stderr or stdout)[:800]}"
        )
    lines = [ln for ln in stdout.splitlines() if ln.strip()]
    for line in reversed(lines):
        if line.strip().startswith("{"):
            try:
                return json.loads(line)
            except json.JSONDecodeError:
                break
    return {}


def _worker_base(collection: str) -> dict[str, Any]:
    return {
        "collection": collection,
        "persist_directory": str(CHROMA_DIR),
        "embedding_model": EMBEDDING_MODEL,
        "api_key": require_openai_api_key(),
    }


def collection_count(collection: str = COLLECTION_NAME) -> int:
    sqlite_count = sqlite_kb.count()
    if sqlite_count > 0:
        return sqlite_count
    try:
        result = _run_worker({**_worker_base(collection), "action": "count"}, timeout=120)
        return int(result.get("count", -1))
    except Exception:
        logger.exception("Could not read Chroma collection count for %s", collection)
        return sqlite_count


def inspect_sources(collection: str = COLLECTION_NAME) -> dict[str, Any]:
    sqlite_data = sqlite_kb.inspect_sources()
    if sqlite_data.get("total", 0) > 0:
        return sqlite_data
    return _run_worker({**_worker_base(collection), "action": "inspect_sources"}, timeout=180)


def _add_batch(collection: str, docs: list, ids: list[str]) -> None:
    payload = {
        **_worker_base(collection),
        "action": "bulk_add",
        "ids": ids,
        "documents": [
            {"page_content": d.page_content, "metadata": dict(d.metadata or {})}
            for d in docs
        ],
    }
    delays = [1, 2, 4]
    last_exc: Exception | None = None
    for attempt, delay in enumerate([0] + delays):
        if delay:
            time.sleep(delay)
        try:
            _run_worker(payload, timeout=600)
            return
        except Exception as exc:
            last_exc = exc
            logger.warning(
                "bulk_add attempt %d failed for batch size=%d: %s",
                attempt + 1,
                len(docs),
                exc,
            )
    raise EmbeddingError(f"bulk_add exhausted retries: {last_exc}")


def _blue_green_swap(expected_count: int) -> None:
    CHROMA_DIR.mkdir(parents=True, exist_ok=True)
    building_count = collection_count(COLLECTION_BUILDING)
    if building_count < 0:
        raise EmbeddingError("Could not verify building collection count")
    if building_count != expected_count:
        raise EmbeddingError(
            f"Building collection count mismatch: expected={expected_count} got={building_count}"
        )

    listed = _run_worker(
        {**_worker_base(COLLECTION_NAME), "action": "list_collections"},
        timeout=60,
    )
    existing = set(listed.get("collections") or [])

    if COLLECTION_OLD in existing:
        _run_worker(
            {**_worker_base(COLLECTION_OLD), "action": "drop_collection"},
            timeout=120,
        )

    if COLLECTION_NAME in existing:
        _run_worker(
            {
                **_worker_base(COLLECTION_NAME),
                "action": "rename_collection",
                "from_collection": COLLECTION_NAME,
                "to_collection": COLLECTION_OLD,
            },
            timeout=600,
        )

    _run_worker(
        {
            **_worker_base(COLLECTION_BUILDING),
            "action": "rename_collection",
            "from_collection": COLLECTION_BUILDING,
            "to_collection": COLLECTION_NAME,
        },
        timeout=600,
    )

    try:
        _run_worker(
            {**_worker_base(COLLECTION_OLD), "action": "drop_collection"},
            timeout=120,
        )
    except Exception:
        logger.exception("Could not drop old collection %s — safe to ignore", COLLECTION_OLD)

    logger.info(
        "Blue-green swap complete active=%s vectors=%d",
        COLLECTION_NAME,
        expected_count,
    )


def _embed_via_sqlite(chunks: list) -> dict[str, int]:
    ids = [str(c.metadata.get("chunk_id")) for c in chunks]
    count = sqlite_kb.replace_all(chunks, ids)
    return {
        "units_submitted": 0,
        "chunks_created": len(chunks),
        "chunks_embedded": count,
        "embedding_errors": 0,
        "batches": (len(chunks) + EMBED_BATCH_SIZE - 1) // EMBED_BATCH_SIZE,
        "backend": "sqlite",
    }


def embed_units(
    units: list[dict[str, Any]],
    *,
    page_store=None,
    doc_store=None,
) -> dict[str, int]:
    """
    Chunk + embed all extraction units. Prefer Chroma blue-green; on native crash
    fall back to SQLite knowledge_vectors.db with the same scope=global schema.
    """
    stats = {
        "units_submitted": len(units),
        "chunks_created": 0,
        "chunks_embedded": 0,
        "embedding_errors": 0,
        "batches": 0,
        "backend": "chroma",
    }
    if not units:
        logger.info("No units to embed")
        return stats

    require_openai_api_key()
    CHROMA_DIR.mkdir(parents=True, exist_ok=True)

    chunks = chunk_units(units)
    stats["chunks_created"] = len(chunks)
    if not chunks:
        logger.warning("Chunking produced zero chunks — aborting embed")
        return stats

    for chunk in chunks:
        meta = dict(chunk.metadata or {})
        meta["scope"] = "global"
        chunk.metadata = meta

    # Chroma native writes segfault on this environment (Python 3.14 / Windows,
    # exit 3221225477). Use SQLite KB with the same blue-green swap semantics.
    # Chroma worker path remains available via FORCE_CHROMA_INGEST=1 for probing.
    force_chroma = (os.getenv("FORCE_CHROMA_INGEST") or "").strip() in {"1", "true", "yes"}
    if not force_chroma:
        logger.warning(
            "Using SQLite knowledge-base store (Chroma native writes unavailable). "
            "Set FORCE_CHROMA_INGEST=1 to force the Chroma blue-green path."
        )
        try:
            sqlite_stats = _embed_via_sqlite(chunks)
            stats.update(sqlite_stats)
            stats["units_submitted"] = len(units)
        except Exception:
            stats["embedding_errors"] += 1
            logger.exception("SQLite KB embed failed")
            raise
    else:
        batch_size = max(1, EMBED_BATCH_SIZE)
        try:
            try:
                _run_worker(
                    {**_worker_base(COLLECTION_BUILDING), "action": "drop_collection"},
                    timeout=60,
                )
            except Exception:
                pass
            for start in range(0, len(chunks), batch_size):
                batch = chunks[start : start + batch_size]
                ids = [str(c.metadata.get("chunk_id")) for c in batch]
                _add_batch(COLLECTION_BUILDING, batch, ids)
                stats["chunks_embedded"] += len(batch)
                stats["batches"] += 1
                logger.info(
                    "EMBEDDED batch %d chunks=%d/%d",
                    stats["batches"],
                    stats["chunks_embedded"],
                    len(chunks),
                )
            _blue_green_swap(expected_count=len(chunks))
        except Exception:
            stats["embedding_errors"] += 1
            logger.exception("Chroma embed failed — falling back to SQLite KB")
            sqlite_stats = _embed_via_sqlite(chunks)
            stats.update(sqlite_stats)
            stats["units_submitted"] = len(units)
            stats["embedding_errors"] = 0
    by_url: dict[str, list[str]] = {}
    for chunk in chunks:
        url = str((chunk.metadata or {}).get("source_url") or "")
        cid = str((chunk.metadata or {}).get("chunk_id") or "")
        if url and cid:
            by_url.setdefault(url, []).append(cid)

    if page_store is not None:
        for url, ids in by_url.items():
            if page_store.get(url) is not None:
                page_store.mark_embedded(url, ids)
    if doc_store is not None:
        for url, ids in by_url.items():
            if doc_store.get(url) is not None:
                doc_store.mark_embedded(url, ids)

    logger.info(
        "Embed summary backend=%s units=%d chunks=%d embedded=%d batches=%d errors=%d",
        stats.get("backend"),
        stats["units_submitted"],
        stats["chunks_created"],
        stats["chunks_embedded"],
        stats["batches"],
        stats["embedding_errors"],
    )
    return stats


def embed_pages(pages: list[dict[str, Any]], page_store) -> dict[str, int]:
    units = [
        {
            "source_url": p.get("url") or "",
            "title": p.get("title") or "",
            "source_type": "html_page",
            "scraped_at": p.get("scraped_at") or "",
            "content": p.get("content") or "",
            "content_hash": p.get("content_hash") or "",
            "scope": "global",
        }
        for p in pages
    ]
    return embed_units(units, page_store=page_store)


_SKIP_ANNUAL_REPORT_RE = re.compile(r"annual[_-]report", re.I)


def embed_missing_linked_docs(
    *,
    max_file_bytes: int = 8 * 1024 * 1024,
    limit: int | None = None,
    url_contains: tuple[str, ...] | None = None,
) -> dict[str, int]:
    """Embed downloaded official PDFs that are on disk but missing from the KB."""
    from ingestion.chunker import chunk_units
    from ingestion.doc_extract import docs_to_units
    from ingestion.doc_store import DocStore
    from rag.urls import canonical_public_url

    from config import DOWNLOADED_DOCS_DIR, DOWNLOADED_DOCS_INDEX_PATH

    stats = {
        "considered": 0,
        "embedded": 0,
        "skipped_existing": 0,
        "skipped_missing_file": 0,
        "skipped_large": 0,
        "skipped_section": 0,
        "skipped_filter": 0,
        "empty": 0,
        "errors": 0,
        "chunks": 0,
    }
    store = DocStore(DOWNLOADED_DOCS_INDEX_PATH, DOWNLOADED_DOCS_DIR)
    present = {
        canonical_public_url(u)
        for u in sqlite_kb.inspect_sources().get("per_source", {})
    }
    docs: list[dict[str, Any]] = []
    for rec in store.all_docs():
        url = canonical_public_url(str(rec.get("url") or ""))
        if not url:
            continue
        stats["considered"] += 1
        if url in present:
            stats["skipped_existing"] += 1
            continue
        path_l = url.lower()
        if _SKIP_ANNUAL_REPORT_RE.search(path_l):
            stats["skipped_section"] += 1
            continue
        if url_contains and not any(part.lower() in path_l for part in url_contains):
            stats["skipped_filter"] += 1
            continue
        local = Path(str(rec.get("local_path") or ""))
        if not local.is_file():
            stats["skipped_missing_file"] += 1
            continue
        if local.stat().st_size > max_file_bytes:
            stats["skipped_large"] += 1
            continue
        docs.append({**rec, "url": url})
        if limit is not None and len(docs) >= limit:
            break

    logger.info("Missing linked docs to embed: %d", len(docs))
    for i, rec in enumerate(docs, start=1):
        url = str(rec.get("url") or "")
        try:
            units, _flagged = docs_to_units([rec])
            chunks = chunk_units(units)
            if not chunks:
                stats["empty"] += 1
                logger.warning("No chunks for missing doc %s", url)
                continue
            ids = [str(c.metadata.get("chunk_id")) for c in chunks]
            sqlite_kb.upsert_source(
                chunks, ids, source_url=url, refresh_index=False
            )
            stats["embedded"] += 1
            stats["chunks"] += len(chunks)
            logger.info(
                "Embedded missing doc %d/%d chunks=%d url=%s",
                i,
                len(docs),
                len(chunks),
                url,
            )
        except Exception:
            stats["errors"] += 1
            logger.exception("Failed embedding missing doc %s", url)

    sqlite_kb.invalidate_index()
    sqlite_kb.warm_index()
    logger.info("Missing linked-doc embed complete %s", stats)
    return stats
