"""
Uploaded-docs vector storage.

Primary target: Chroma collection `ncgtc_uploaded_docs` (separate from website KB).
On environments where Chroma's native write path segfaults (seen on Python 3.14 /
Windows), we automatically fall back to a SQLite vector mirror with the same
metadata contract (doc_id, filename, scope, session_id, uploaded_by, …).
"""

from __future__ import annotations

import json
import logging
import math
import sqlite3
import subprocess
import sys
import tempfile
import threading
import uuid
from pathlib import Path
from typing import Any

from langchain_core.documents import Document

from config import (
    CHROMA_DIR,
    DATA_DIR,
    EMBEDDING_MODEL,
    OPENAI_API_KEY,
    SESSION_SCOPE_SCORE_BOOST,
    UPLOADED_DOCS_COLLECTION,
)

logger = logging.getLogger("ncgtc.documents.vectorstore")

SQLITE_VECTOR_PATH = Path(DATA_DIR / "uploaded_vectors.db")

# Touched only after a real successful Chroma write. Spawning a subprocess just
# to import chromadb/langchain and find nothing there costs several seconds per
# chat message — skip that subprocess entirely until we know Chroma actually
# holds uploaded-doc data.
_CHROMA_OK_MARKER = DATA_DIR / ".uploaded_docs_chroma_ok"

_index_lock = threading.RLock()
# In-memory ANN: matrix[n,d], norms[n], contents, metas
_UPLOAD_INDEX: dict[str, Any] | None = None
_SESSION_CACHE: dict[str, bool] = {}
_GLOBAL_CACHE: bool | None = None


def _require_api_key() -> str:
    if not OPENAI_API_KEY:
        raise RuntimeError("OPENAI_API_KEY is not configured")
    return OPENAI_API_KEY


def _embed_texts(texts: list[str]) -> list[list[float]]:
    from langchain_openai import OpenAIEmbeddings

    emb = OpenAIEmbeddings(model=EMBEDDING_MODEL, api_key=_require_api_key())
    return emb.embed_documents(texts)


def _embed_query(query: str) -> list[float]:
    """Prefer the shared KB embeddings client so chat turns only hit OpenAI once."""
    try:
        from ingestion.sqlite_kb import embed_query

        return embed_query(query)
    except Exception:
        from langchain_openai import OpenAIEmbeddings

        return OpenAIEmbeddings(model=EMBEDDING_MODEL, api_key=_require_api_key()).embed_query(
            query
        )

def _chroma_add_via_subprocess(payload_path: Path) -> bool:
    worker = Path(__file__).with_name("_chroma_worker.py")
    try:
        completed = subprocess.run(
            [sys.executable, str(worker), str(payload_path)],
            capture_output=True,
            text=True,
            timeout=300,
            check=False,
        )
    except Exception:
        logger.exception("Chroma worker failed to launch")
        return False

    if completed.returncode == 0 and "CHROMA_OK" in (completed.stdout or ""):
        logger.info("Chroma subprocess write succeeded for %s", UPLOADED_DOCS_COLLECTION)
        try:
            _CHROMA_OK_MARKER.parent.mkdir(parents=True, exist_ok=True)
            _CHROMA_OK_MARKER.touch()
        except OSError:
            logger.warning("Could not write Chroma-ok marker; search will still try Chroma each time")
        return True

    logger.warning(
        "Chroma subprocess write failed (code=%s). stderr=%s",
        completed.returncode,
        (completed.stderr or "")[:500],
    )
    return False


def _init_sqlite(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS uploaded_chunks (
            id TEXT PRIMARY KEY,
            collection TEXT NOT NULL,
            doc_id TEXT NOT NULL,
            content TEXT NOT NULL,
            metadata_json TEXT NOT NULL,
            embedding_json TEXT NOT NULL
        )
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_uploaded_chunks_doc "
        "ON uploaded_chunks(doc_id)"
    )


def _sqlite_add(docs: list[Document], ids: list[str]) -> None:
    texts = [d.page_content for d in docs]
    vectors = _embed_texts(texts)
    SQLITE_VECTOR_PATH.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(str(SQLITE_VECTOR_PATH)) as conn:
        _init_sqlite(conn)
        for doc_id_key, doc, vec in zip(ids, docs, vectors, strict=True):
            meta = dict(doc.metadata or {})
            if not meta.get("scope") and meta.get("session_id"):
                meta["scope"] = "session"
            conn.execute(
                """
                INSERT OR REPLACE INTO uploaded_chunks
                (id, collection, doc_id, content, metadata_json, embedding_json)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    doc_id_key,
                    UPLOADED_DOCS_COLLECTION,
                    str(meta.get("doc_id") or ""),
                    doc.page_content,
                    json.dumps(meta, ensure_ascii=False),
                    json.dumps(vec),
                ),
            )
        conn.commit()
    logger.info(
        "SQLite vector fallback stored %d chunks in logical collection=%s",
        len(ids),
        UPLOADED_DOCS_COLLECTION,
    )
    # Keep the in-memory ANN index fresh after every write.
    invalidate_upload_index()


def embed_documents(docs: list[Document]) -> list[str]:
    if not docs:
        return []

    for doc in docs:
        meta = dict(doc.metadata or {})
        if not meta.get("scope"):
            if meta.get("session_id"):
                meta["scope"] = "session"
            else:
                logger.warning(
                    "embed_documents: chunk missing scope and session_id — leaving untagged"
                )
        if meta.get("scope") == "session" and not meta.get("session_id"):
            raise ValueError("session-scoped chunk missing session_id")
        doc.metadata = meta

    ids = [str(uuid.uuid4()) for _ in docs]

    # Chroma native writes segfault on this environment — skip straight to SQLite
    # unless explicitly forced. Avoids a multi-second crashing subprocess per upload.
    force_chroma = False
    try:
        import os

        force_chroma = (os.getenv("FORCE_CHROMA_UPLOAD") or "").strip().lower() in {
            "1",
            "true",
            "yes",
        }
    except Exception:
        force_chroma = False

    chroma_ok = False
    if force_chroma:
        payload = {
            "collection": UPLOADED_DOCS_COLLECTION,
            "persist_directory": str(CHROMA_DIR),
            "embedding_model": EMBEDDING_MODEL,
            "api_key": _require_api_key(),
            "ids": ids,
            "documents": [
                {"page_content": d.page_content, "metadata": dict(d.metadata or {})}
                for d in docs
            ],
        }
        with tempfile.TemporaryDirectory() as tmp:
            payload_path = Path(tmp) / "payload.json"
            payload_path.write_text(json.dumps(payload), encoding="utf-8")
            chroma_ok = _chroma_add_via_subprocess(payload_path)

    if not chroma_ok:
        logger.info(
            "Storing uploaded docs in SQLite vector store (Chroma skipped/unavailable)."
        )
        _sqlite_add(docs, ids)

    return ids


def _chroma_search_via_subprocess(
    query: str,
    top_k: int,
    *,
    session_id: str | None = None,
) -> list[dict[str, Any]] | None:
    worker = Path(__file__).with_name("_chroma_worker.py")
    payload = {
        "action": "search",
        "collection": UPLOADED_DOCS_COLLECTION,
        "persist_directory": str(CHROMA_DIR),
        "embedding_model": EMBEDDING_MODEL,
        "api_key": _require_api_key(),
        "query": query,
        "k": top_k,
        "session_id": session_id or "",
    }
    with tempfile.TemporaryDirectory() as tmp:
        payload_path = Path(tmp) / "search.json"
        payload_path.write_text(json.dumps(payload), encoding="utf-8")
        try:
            completed = subprocess.run(
                [sys.executable, str(worker), str(payload_path)],
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
        except Exception:
            logger.exception("Chroma search worker failed to launch")
            return None

    stdout = completed.stdout or ""
    if completed.returncode != 0 or "CHROMA_OK" not in stdout:
        logger.debug(
            "Chroma search subprocess unavailable (code=%s); using SQLite fallback only. stderr=%s",
            completed.returncode,
            (completed.stderr or "")[:300],
        )
        return None

    lines = [line for line in stdout.splitlines() if line.strip()]
    for line in reversed(lines):
        if line.strip().startswith("["):
            try:
                return json.loads(line)
            except json.JSONDecodeError:
                break
    return []


def _chroma_delete_via_subprocess(payload_extra: dict[str, Any]) -> bool:
    worker = Path(__file__).with_name("_chroma_worker.py")
    payload = {
        "collection": UPLOADED_DOCS_COLLECTION,
        "persist_directory": str(CHROMA_DIR),
        "embedding_model": EMBEDDING_MODEL,
        "api_key": _require_api_key(),
        **payload_extra,
    }
    with tempfile.TemporaryDirectory() as tmp:
        payload_path = Path(tmp) / "delete.json"
        payload_path.write_text(json.dumps(payload), encoding="utf-8")
        try:
            completed = subprocess.run(
                [sys.executable, str(worker), str(payload_path)],
                capture_output=True,
                text=True,
                timeout=120,
                check=False,
            )
        except Exception:
            logger.exception("Chroma delete worker failed to launch")
            return False
    return completed.returncode == 0 and "CHROMA_OK" in (completed.stdout or "")


def delete_by_doc_id(doc_id: str) -> None:
    """Full vector purge for a document via metadata filter / SQL delete."""
    chroma_ok = False
    try:
        chroma_ok = _chroma_delete_via_subprocess({"action": "delete", "doc_id": doc_id})
    except Exception:
        logger.exception("Chroma delete subprocess error for doc_id=%s", doc_id)

    SQLITE_VECTOR_PATH.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(str(SQLITE_VECTOR_PATH)) as conn:
        _init_sqlite(conn)
        cur = conn.execute("DELETE FROM uploaded_chunks WHERE doc_id = ?", (doc_id,))
        conn.commit()
        logger.info(
            "SQLite vector purge doc_id=%s rows=%d chroma_ok=%s",
            doc_id,
            cur.rowcount,
            chroma_ok,
        )
    invalidate_upload_index()


def delete_by_session_id(session_id: str) -> None:
    """Delete all session-scoped vectors for a chat session. Never touches global."""
    sid = (session_id or "").strip()
    if not sid:
        return

    chroma_ok = False
    try:
        chroma_ok = _chroma_delete_via_subprocess(
            {"action": "delete_session", "session_id": sid}
        )
    except Exception:
        logger.exception("Chroma session delete subprocess error for session_id=%s", sid)

    SQLITE_VECTOR_PATH.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(str(SQLITE_VECTOR_PATH)) as conn:
        _init_sqlite(conn)
        # Filter in Python on metadata_json — SQLite JSON1 may not be available.
        rows = conn.execute(
            "SELECT id, metadata_json FROM uploaded_chunks WHERE collection = ?",
            (UPLOADED_DOCS_COLLECTION,),
        ).fetchall()
        to_delete: list[str] = []
        for row_id, meta_json in rows:
            try:
                meta = json.loads(meta_json)
            except json.JSONDecodeError:
                continue
            if meta.get("scope") == "session" and meta.get("session_id") == sid:
                to_delete.append(row_id)
        for row_id in to_delete:
            conn.execute("DELETE FROM uploaded_chunks WHERE id = ?", (row_id,))
        conn.commit()
        logger.info(
            "SQLite session vector purge session_id=%s rows=%d chroma_ok=%s",
            sid,
            len(to_delete),
            chroma_ok,
        )
    invalidate_upload_index()


def list_session_leading_chunks(
    session_id: str,
    *,
    per_doc: int = 8,
    max_total: int = 12,
    min_chars: int = 180,
    doc_id: str | None = None,
    latest_only: bool = False,
) -> list[dict[str, Any]]:
    """
    Return early, content-rich chunks from each session-scoped upload.

    Used for "explain/summarize this document" where cosine similarity on a vague
    query often ranks near-empty PDF page headers above the actual overview text.

    If doc_id is set, only that upload is returned. If latest_only is True and
    no doc_id is set, only the newest upload (by uploaded_at) is returned.
    """
    sid = (session_id or "").strip()
    if not sid or not SQLITE_VECTOR_PATH.exists():
        return []

    with sqlite3.connect(str(SQLITE_VECTOR_PATH)) as conn:
        _init_sqlite(conn)
        # Narrow by session_id in JSON to avoid scanning thousands of unrelated rows.
        rows = conn.execute(
            """
            SELECT content, metadata_json
            FROM uploaded_chunks
            WHERE collection = ?
              AND metadata_json LIKE ?
            """,
            (UPLOADED_DOCS_COLLECTION, f'%"session_id": "{sid}"%'),
        ).fetchall()

    by_doc: dict[str, list[tuple[int, str, dict[str, Any]]]] = {}
    for content, meta_json in rows:
        meta = json.loads(meta_json)
        if str(meta.get("scope") or "").lower() != "session":
            continue
        if str(meta.get("session_id") or "").strip() != sid:
            continue
        text = (content or "").strip()
        if len(text) < min_chars:
            continue
        did = str(meta.get("doc_id") or meta.get("filename") or "doc")
        if doc_id and did != doc_id:
            continue
        try:
            idx = int(meta.get("chunk_index") or 0)
        except (TypeError, ValueError):
            idx = 0
        by_doc.setdefault(did, []).append((idx, text, meta))

    results: list[dict[str, Any]] = []
    # Prefer the most recently uploaded docs first (uploaded_at descending).
    # Within a doc, prefer overview chunks (chunk_index 0 / csv_overview) first.
    ordered_docs = sorted(
        by_doc.items(),
        key=lambda kv: str((kv[1][0][2] if kv[1] else {}).get("uploaded_at") or ""),
        reverse=True,
    )
    if latest_only and ordered_docs:
        ordered_docs = ordered_docs[:1]

    for _doc_id, items in ordered_docs:
        def _sort_key(t: tuple[int, str, dict[str, Any]]) -> tuple[int, int]:
            idx, _text, meta = t
            kind = str(meta.get("chunk_kind") or "")
            overview = 0 if kind in {"csv_overview", "overview"} or idx == 0 else 1
            return (overview, idx)

        items.sort(key=_sort_key)
        taken = 0
        for idx, text, meta in items:
            if taken >= per_doc or len(results) >= max_total:
                break
            # Artificial high score so summarize path wins the grounding gate.
            # Slight decay by chunk_index so earlier overview text ranks first.
            kind = str(meta.get("chunk_kind") or "")
            if kind == "csv_overview":
                score = 0.99
            else:
                score = max(0.55, 0.95 - (idx * 0.02))
            results.append({"content": text, "metadata": meta, "score": score})
            taken += 1
        if len(results) >= max_total:
            break

    logger.info(
        "list_session_leading_chunks session=%s docs=%d chunks=%d doc_id=%s latest_only=%s",
        sid[:36],
        len(by_doc),
        len(results),
        (doc_id or "")[:36],
        latest_only,
    )
    return results


def session_has_uploads(session_id: str) -> bool:
    sid = (session_id or "").strip()
    if not sid or not SQLITE_VECTOR_PATH.exists():
        return False
    cached = _SESSION_CACHE.get(sid)
    if cached is not None:
        return cached

    # Prefer in-memory index when warm (no full DB scan).
    index = _UPLOAD_INDEX
    if index is not None:
        found = any(
            str(m.get("scope") or "").lower() == "session"
            and str(m.get("session_id") or "").strip() == sid
            for m in index["metas"]
        )
        _SESSION_CACHE[sid] = found
        return found

    # Fast path: JSON LIKE filter avoids decoding every embedding row.
    needle = f'%"session_id": "{sid}"%'
    with sqlite3.connect(str(SQLITE_VECTOR_PATH)) as conn:
        _init_sqlite(conn)
        row = conn.execute(
            """
            SELECT 1 FROM uploaded_chunks
            WHERE collection = ? AND metadata_json LIKE ?
            LIMIT 1
            """,
            (UPLOADED_DOCS_COLLECTION, needle),
        ).fetchone()
    found = row is not None
    _SESSION_CACHE[sid] = found
    return found


def has_global_uploads() -> bool:
    """True if any admin (scope=global) document is embedded."""
    global _GLOBAL_CACHE
    if _GLOBAL_CACHE is not None:
        return _GLOBAL_CACHE

    index = _UPLOAD_INDEX
    if index is not None:
        found = any(str(m.get("scope") or "").lower() == "global" for m in index["metas"])
        _GLOBAL_CACHE = found
        return found

    if not SQLITE_VECTOR_PATH.exists():
        _GLOBAL_CACHE = False
        return False

    with sqlite3.connect(str(SQLITE_VECTOR_PATH)) as conn:
        _init_sqlite(conn)
        row = conn.execute(
            """
            SELECT 1 FROM uploaded_chunks
            WHERE collection = ?
              AND (
                metadata_json LIKE '%"scope": "global"%'
                OR metadata_json LIKE '%"scope":"global"%'
              )
            LIMIT 1
            """,
            (UPLOADED_DOCS_COLLECTION,),
        ).fetchone()
    found = row is not None
    _GLOBAL_CACHE = found
    return found


def list_global_leading_chunks(
    *,
    per_doc: int = 8,
    max_total: int = 12,
    min_chars: int = 180,
) -> list[dict[str, Any]]:
    """Content-rich leading chunks from admin global uploads (all chats)."""
    if not SQLITE_VECTOR_PATH.exists():
        return []

    with sqlite3.connect(str(SQLITE_VECTOR_PATH)) as conn:
        _init_sqlite(conn)
        rows = conn.execute(
            """
            SELECT content, metadata_json
            FROM uploaded_chunks
            WHERE collection = ?
              AND (
                metadata_json LIKE '%"scope": "global"%'
                OR metadata_json LIKE '%"scope":"global"%'
              )
            """,
            (UPLOADED_DOCS_COLLECTION,),
        ).fetchall()

    by_doc: dict[str, list[tuple[int, str, dict[str, Any]]]] = {}
    for content, meta_json in rows:
        meta = json.loads(meta_json)
        if str(meta.get("scope") or "").lower() != "global":
            continue
        text = (content or "").strip()
        if len(text) < min_chars:
            continue
        did = str(meta.get("doc_id") or meta.get("filename") or "doc")
        try:
            idx = int(meta.get("chunk_index") or 0)
        except (TypeError, ValueError):
            idx = 0
        by_doc.setdefault(did, []).append((idx, text, meta))

    results: list[dict[str, Any]] = []
    ordered_docs = sorted(
        by_doc.items(),
        key=lambda kv: str((kv[1][0][2] if kv[1] else {}).get("uploaded_at") or ""),
        reverse=True,
    )
    for _doc_id, items in ordered_docs:

        def _sort_key(t: tuple[int, str, dict[str, Any]]) -> tuple[int, int]:
            idx, _text, meta = t
            kind = str(meta.get("chunk_kind") or "")
            overview = 0 if kind in {"csv_overview", "overview"} or idx == 0 else 1
            return (overview, idx)

        items.sort(key=_sort_key)
        taken = 0
        for idx, text, meta in items:
            if taken >= per_doc or len(results) >= max_total:
                break
            kind = str(meta.get("chunk_kind") or "")
            score = 0.99 if kind == "csv_overview" else max(0.55, 0.95 - (idx * 0.02))
            results.append({"content": text, "metadata": meta, "score": score})
            taken += 1
        if len(results) >= max_total:
            break

    logger.info("list_global_leading_chunks docs=%d chunks=%d", len(by_doc), len(results))
    return results


def _scope_allows(meta: dict[str, Any], session_id: str | None) -> bool:
    """
    Hard filter: scope == global OR (scope == session AND session_id matches).
    Untagged rows never leak across sessions — backfill scope explicitly.
    """
    scope = str(meta.get("scope") or "").strip().lower()
    if not scope:
        logger.warning("upload chunk missing scope tag — excluding from search")
        return False
    if scope == "global":
        return True
    if scope == "session":
        sid = (session_id or "").strip()
        return bool(sid) and str(meta.get("session_id") or "").strip() == sid
    return False


def invalidate_upload_index() -> None:
    global _UPLOAD_INDEX, _SESSION_CACHE, _GLOBAL_CACHE
    with _index_lock:
        _UPLOAD_INDEX = None
        _SESSION_CACHE.clear()
        _GLOBAL_CACHE = None


def warm_upload_index() -> int:
    """Load uploaded vectors into RAM for fast cosine search (numpy)."""
    global _UPLOAD_INDEX
    if not SQLITE_VECTOR_PATH.exists():
        return 0
    import numpy as np

    with sqlite3.connect(str(SQLITE_VECTOR_PATH)) as conn:
        _init_sqlite(conn)
        rows = conn.execute(
            """
            SELECT content, metadata_json, embedding_json
            FROM uploaded_chunks
            WHERE collection = ?
            """,
            (UPLOADED_DOCS_COLLECTION,),
        ).fetchall()
    if not rows:
        with _index_lock:
            _UPLOAD_INDEX = {
                "matrix": np.zeros((0, 1), dtype=np.float32),
                "norms": np.zeros((0,), dtype=np.float32),
                "contents": [],
                "metas": [],
            }
        return 0

    contents: list[str] = []
    metas: list[dict[str, Any]] = []
    vectors: list[list[float]] = []
    for content, meta_json, emb_json in rows:
        contents.append(content or "")
        metas.append(json.loads(meta_json))
        vectors.append(json.loads(emb_json))

    matrix = np.asarray(vectors, dtype=np.float32)
    norms = np.linalg.norm(matrix, axis=1)
    norms[norms == 0] = 1.0
    with _index_lock:
        _UPLOAD_INDEX = {
            "matrix": matrix,
            "norms": norms,
            "contents": contents,
            "metas": metas,
        }
    logger.info("Upload in-memory index ready vectors=%d dim=%d", matrix.shape[0], matrix.shape[1])
    return int(matrix.shape[0])


def _get_upload_index() -> dict[str, Any] | None:
    global _UPLOAD_INDEX
    with _index_lock:
        if _UPLOAD_INDEX is not None:
            return _UPLOAD_INDEX
    warm_upload_index()
    with _index_lock:
        return _UPLOAD_INDEX


def _cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=False))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0.0 or nb == 0.0:
        return 0.0
    return dot / (na * nb)


def search_uploaded(
    query: str,
    *,
    top_k: int = 5,
    score_threshold: float = 0.0,
    query_embedding: list[float] | None = None,
    session_id: str | None = None,
) -> list[dict[str, Any]]:
    """Searches the SQLite upload store via in-memory ANN when available."""
    if not SQLITE_VECTOR_PATH.exists():
        return []
    qvec = query_embedding if query_embedding is not None else _embed_query(query)
    index = _get_upload_index()
    k = max(1, int(top_k))

    if index is not None and len(index["contents"]) > 0:
        import numpy as np

        q = np.asarray(qvec, dtype=np.float32)
        qn = float(np.linalg.norm(q)) or 1.0
        scores = (index["matrix"] @ q) / (index["norms"] * qn)
        # Prefer a larger candidate pool then apply scope filter.
        pool = min(len(scores), max(k * 40, 80))
        if scores.shape[0] > pool:
            cand = np.argpartition(-scores, pool)[:pool]
        else:
            cand = np.arange(scores.shape[0])
        cand = cand[np.argsort(-scores[cand])]

        out: list[dict[str, Any]] = []
        for i in cand:
            meta = index["metas"][int(i)]
            if not _scope_allows(meta, session_id):
                continue
            score = float(scores[int(i)])
            if str(meta.get("scope") or "").lower() == "session":
                score = min(1.0, score * SESSION_SCOPE_SCORE_BOOST)
            if score < score_threshold:
                continue
            out.append(
                {
                    "content": index["contents"][int(i)],
                    "metadata": meta,
                    "score": score,
                }
            )
            if len(out) >= k:
                break
        return out

    # Slow fallback (index empty / unavailable)
    with sqlite3.connect(str(SQLITE_VECTOR_PATH)) as conn:
        _init_sqlite(conn)
        rows = conn.execute(
            """
            SELECT content, metadata_json, embedding_json
            FROM uploaded_chunks
            WHERE collection = ?
            """,
            (UPLOADED_DOCS_COLLECTION,),
        ).fetchall()

    scored: list[dict[str, Any]] = []
    for content, meta_json, emb_json in rows:
        meta = json.loads(meta_json)
        if not _scope_allows(meta, session_id):
            continue
        vec = json.loads(emb_json)
        score = _cosine(qvec, vec)
        if score < score_threshold:
            continue
        if str(meta.get("scope") or "").lower() == "session":
            score = min(1.0, score * SESSION_SCOPE_SCORE_BOOST)
        scored.append({"content": content, "metadata": meta, "score": score})
    scored.sort(key=lambda x: x["score"], reverse=True)
    return scored[:k]


def _normalize_chroma_score(raw_score: float) -> float:
    try:
        score = float(raw_score)
    except (TypeError, ValueError):
        return 0.0
    if score < 0:
        return 0.0
    if score > 1.0:
        return 1.0 / (1.0 + score)
    return score


def search_uploaded_combined(
    query: str,
    *,
    top_k: int = 5,
    score_threshold: float = 0.0,
    session_id: str | None = None,
    query_embedding: list[float] | None = None,
) -> list[dict[str, Any]]:
    """
    Search admin/end-user uploaded documents for RAG grounding with mandatory
    scope filtering: global OR (session AND matching session_id).
    Session-scoped hits get a small score boost (~1.1x).

    Chroma subprocess search is skipped unless the ok-marker exists — spawning a
    crashing worker costs seconds per chat message on this environment.
    """
    results: list[dict[str, Any]] = []
    qvec = query_embedding

    chroma_hits: list[dict[str, Any]] | None = None
    if _CHROMA_OK_MARKER.exists():
        try:
            chroma_hits = _chroma_search_via_subprocess(
                query, top_k * 3, session_id=session_id
            )
        except Exception:
            logger.exception("Chroma search subprocess errored; using SQLite fallback only")
            chroma_hits = None

    for hit in chroma_hits or []:
        meta = dict(hit.get("metadata") or {})
        if not _scope_allows(meta, session_id):
            continue
        norm = _normalize_chroma_score(hit.get("score"))
        if str(meta.get("scope") or "").lower() == "session":
            norm = min(1.0, norm * SESSION_SCOPE_SCORE_BOOST)
        if norm < score_threshold:
            continue
        results.append(
            {
                "content": hit.get("page_content") or "",
                "metadata": meta,
                "score": norm,
            }
        )

    try:
        results.extend(
            search_uploaded(
                query,
                top_k=top_k * 3,
                score_threshold=score_threshold,
                session_id=session_id,
                query_embedding=qvec,
            )
        )
    except Exception:
        logger.exception("SQLite fallback search for uploaded docs failed")

    deduped: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    results.sort(key=lambda r: r["score"], reverse=True)
    for r in results:
        key = (
            str((r.get("metadata") or {}).get("filename") or ""),
            (r.get("content") or "")[:200],
        )
        if key in seen:
            continue
        seen.add(key)
        deduped.append(r)
    return deduped[:top_k]
