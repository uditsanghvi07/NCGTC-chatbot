"""
SQLite-backed knowledge-base vectors with an in-memory ANN index for fast search.

Used when Chroma native bindings crash on write (Python 3.14 / Windows).
"""

from __future__ import annotations

import json
import logging
import math
import sqlite3
import threading
from pathlib import Path
from typing import Any

from config import DATA_DIR, EMBEDDING_MODEL, OPENAI_API_KEY

logger = logging.getLogger("ncgtc.ingest.sqlite_kb")

SQLITE_KB_PATH = DATA_DIR / "knowledge_vectors.db"
COLLECTION = "ncgtc_knowledge_base"

_embeddings_client = None
_index_lock = threading.RLock()
# In-memory index: (matrix[n,d] float32, norms[n], contents, metas)
_INDEX: dict[str, Any] | None = None


def _require_api_key() -> str:
    if not OPENAI_API_KEY:
        raise RuntimeError("OPENAI_API_KEY is not configured")
    return OPENAI_API_KEY


def _get_embeddings_client():
    global _embeddings_client
    if _embeddings_client is None:
        from langchain_openai import OpenAIEmbeddings

        _embeddings_client = OpenAIEmbeddings(
            model=EMBEDDING_MODEL, api_key=_require_api_key()
        )
    return _embeddings_client


def _embed_texts(texts: list[str]) -> list[list[float]]:
    return _get_embeddings_client().embed_documents(texts)


def embed_query(query: str) -> list[float]:
    """Shared query embedding used by KB + uploaded-doc search in one chat turn."""
    return _get_embeddings_client().embed_query(query)


def _init(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS kb_chunks (
            id TEXT PRIMARY KEY,
            collection TEXT NOT NULL,
            source_url TEXT NOT NULL,
            content TEXT NOT NULL,
            metadata_json TEXT NOT NULL,
            embedding_json TEXT NOT NULL
        )
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_kb_chunks_source ON kb_chunks(source_url)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_kb_chunks_collection ON kb_chunks(collection)"
    )


def replace_all(docs: list[Any], ids: list[str]) -> int:
    if not docs:
        return 0
    texts = [d.page_content for d in docs]
    vectors: list[list[float]] = []
    batch = 100
    for start in range(0, len(texts), batch):
        vectors.extend(_embed_texts(texts[start : start + batch]))
        logger.info("SQLite KB embedded %d/%d", min(start + batch, len(texts)), len(texts))

    SQLITE_KB_PATH.parent.mkdir(parents=True, exist_ok=True)
    staging = f"{COLLECTION}__building"
    with sqlite3.connect(str(SQLITE_KB_PATH)) as conn:
        _init(conn)
        conn.execute("DELETE FROM kb_chunks WHERE collection = ?", (staging,))
        for doc_id, doc, vec in zip(ids, docs, vectors, strict=True):
            meta = dict(doc.metadata or {})
            meta.setdefault("scope", "global")
            conn.execute(
                """
                INSERT OR REPLACE INTO kb_chunks
                (id, collection, source_url, content, metadata_json, embedding_json)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    doc_id,
                    staging,
                    str(meta.get("source_url") or meta.get("url") or ""),
                    doc.page_content,
                    json.dumps(meta, ensure_ascii=False),
                    json.dumps(vec),
                ),
            )
        conn.execute("DELETE FROM kb_chunks WHERE collection = ?", (COLLECTION,))
        conn.execute(
            "UPDATE kb_chunks SET collection = ? WHERE collection = ?",
            (COLLECTION, staging),
        )
        conn.commit()
        count = conn.execute(
            "SELECT COUNT(*) FROM kb_chunks WHERE collection = ?",
            (COLLECTION,),
        ).fetchone()[0]
    logger.info("SQLite KB swap complete vectors=%d path=%s", count, SQLITE_KB_PATH)
    invalidate_index()
    warm_index()
    return int(count)


def count() -> int:
    if not SQLITE_KB_PATH.exists():
        return 0
    with sqlite3.connect(str(SQLITE_KB_PATH)) as conn:
        _init(conn)
        row = conn.execute(
            "SELECT COUNT(*) FROM kb_chunks WHERE collection = ?",
            (COLLECTION,),
        ).fetchone()
    return int(row[0])


def invalidate_index() -> None:
    global _INDEX
    with _index_lock:
        _INDEX = None


def warm_index() -> int:
    """Load all KB vectors into RAM (numpy) once — turns 12s scans into <50ms."""
    global _INDEX
    if not SQLITE_KB_PATH.exists():
        return 0
    import numpy as np

    with sqlite3.connect(str(SQLITE_KB_PATH)) as conn:
        _init(conn)
        rows = conn.execute(
            """
            SELECT content, metadata_json, embedding_json
            FROM kb_chunks
            WHERE collection = ?
            """,
            (COLLECTION,),
        ).fetchall()

    if not rows:
        with _index_lock:
            _INDEX = None
        return 0

    contents: list[str] = []
    metas: list[dict[str, Any]] = []
    vectors: list[list[float]] = []
    for content, meta_json, emb_json in rows:
        contents.append(content)
        metas.append(json.loads(meta_json))
        vectors.append(json.loads(emb_json))

    matrix = np.asarray(vectors, dtype=np.float32)
    norms = np.linalg.norm(matrix, axis=1)
    norms[norms == 0] = 1.0

    with _index_lock:
        _INDEX = {
            "matrix": matrix,
            "norms": norms,
            "contents": contents,
            "metas": metas,
        }
    logger.info("SQLite KB in-memory index ready vectors=%d dim=%d", matrix.shape[0], matrix.shape[1])
    return int(matrix.shape[0])


def _cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=False))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0 or nb == 0:
        return 0.0
    return dot / (na * nb)


def search(
    query: str,
    *,
    top_k: int = 5,
    score_threshold: float = 0.0,
    query_embedding: list[float] | None = None,
) -> list[dict[str, Any]]:
    if not SQLITE_KB_PATH.exists():
        return []

    qvec = query_embedding if query_embedding is not None else embed_query(query)

    with _index_lock:
        index = _INDEX

    if index is None:
        # Lazy warm on first search if startup warm-up hasn't run yet.
        warm_index()
        with _index_lock:
            index = _INDEX

    if index is not None:
        import numpy as np

        q = np.asarray(qvec, dtype=np.float32)
        qn = float(np.linalg.norm(q)) or 1.0
        scores = (index["matrix"] @ q) / (index["norms"] * qn)
        k = max(1, int(top_k))
        # argpartition for top-k without full sort when n is large
        if scores.shape[0] > k:
            idx = np.argpartition(-scores, k)[:k]
            idx = idx[np.argsort(-scores[idx])]
        else:
            idx = np.argsort(-scores)
        out: list[dict[str, Any]] = []
        for i in idx:
            score = float(scores[i])
            if score < score_threshold:
                continue
            out.append(
                {
                    "content": index["contents"][int(i)],
                    "metadata": index["metas"][int(i)],
                    "score": score,
                }
            )
        return out

    # Fallback path (no index): slow full scan
    with sqlite3.connect(str(SQLITE_KB_PATH)) as conn:
        _init(conn)
        rows = conn.execute(
            """
            SELECT content, metadata_json, embedding_json
            FROM kb_chunks
            WHERE collection = ?
            """,
            (COLLECTION,),
        ).fetchall()
    scored: list[dict[str, Any]] = []
    for content, meta_json, emb_json in rows:
        score = _cosine(qvec, json.loads(emb_json))
        if score < score_threshold:
            continue
        scored.append(
            {
                "content": content,
                "metadata": json.loads(meta_json),
                "score": score,
            }
        )
    scored.sort(key=lambda x: x["score"], reverse=True)
    return scored[:top_k]


def upsert_source(
    docs: list[Any],
    ids: list[str],
    *,
    source_url: str,
) -> int:
    """
    Replace all KB chunks for one source_url without rebuilding the whole KB.

    Used for curated/manual pages so we can add revenue notes etc. without a
    full `ingest.py --embed-only` run.
    """
    if not docs:
        return 0
    if len(docs) != len(ids):
        raise ValueError("docs and ids length mismatch")
    url = (source_url or "").strip()
    if not url:
        raise ValueError("source_url is required")

    texts = [d.page_content for d in docs]
    vectors = _embed_texts(texts)

    SQLITE_KB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(str(SQLITE_KB_PATH)) as conn:
        _init(conn)
        deleted = conn.execute(
            "DELETE FROM kb_chunks WHERE collection = ? AND source_url = ?",
            (COLLECTION, url),
        ).rowcount
        for doc_id, doc, vec in zip(ids, docs, vectors, strict=True):
            meta = dict(doc.metadata or {})
            meta.setdefault("scope", "global")
            meta.setdefault("source_url", url)
            meta.setdefault("url", url)
            conn.execute(
                """
                INSERT OR REPLACE INTO kb_chunks
                (id, collection, source_url, content, metadata_json, embedding_json)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    doc_id,
                    COLLECTION,
                    url,
                    doc.page_content,
                    json.dumps(meta, ensure_ascii=False),
                    json.dumps(vec),
                ),
            )
        conn.commit()
    logger.info(
        "SQLite KB upsert source_url=%s deleted=%d inserted=%d",
        url,
        deleted,
        len(ids),
    )
    invalidate_index()
    warm_index()
    return len(ids)


def inspect_sources() -> dict[str, Any]:
    if not SQLITE_KB_PATH.exists():
        return {"total": 0, "per_source": {}}
    with sqlite3.connect(str(SQLITE_KB_PATH)) as conn:
        _init(conn)
        rows = conn.execute(
            "SELECT metadata_json FROM kb_chunks WHERE collection = ?",
            (COLLECTION,),
        ).fetchall()
    counts: dict[str, int] = {}
    for (meta_json,) in rows:
        meta = json.loads(meta_json)
        key = str(meta.get("source_url") or meta.get("url") or "<unknown>")
        counts[key] = counts.get(key, 0) + 1
    return {"total": len(rows), "per_source": counts}
