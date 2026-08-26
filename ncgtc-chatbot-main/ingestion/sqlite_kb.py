"""
SQLite-backed knowledge-base vectors with an in-memory ANN index for fast search.

Used when Chroma native bindings crash on write (Python 3.14 / Windows).
"""

from __future__ import annotations

import json
import logging
import math
import re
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


def repair_public_source_urls() -> int:
    """Rewrite file:// PDF hashes and double-slash ncgtc.in paths to public URLs."""
    if not SQLITE_KB_PATH.exists():
        return 0
    from rag.urls import rewrite_chunk_metadata

    updated = 0
    with sqlite3.connect(str(SQLITE_KB_PATH)) as conn:
        _init(conn)
        rows = conn.execute(
            """
            SELECT id, source_url, metadata_json
            FROM kb_chunks
            WHERE collection = ?
            """,
            (COLLECTION,),
        ).fetchall()
        for chunk_id, source_url, meta_json in rows:
            try:
                meta = json.loads(meta_json)
            except Exception:
                continue
            rewritten = rewrite_chunk_metadata(meta)
            new_url = str(rewritten.get("source_url") or source_url or "")
            if rewritten == meta and new_url == (source_url or ""):
                continue
            conn.execute(
                """
                UPDATE kb_chunks
                SET source_url = ?, metadata_json = ?
                WHERE id = ?
                """,
                (new_url, json.dumps(rewritten, ensure_ascii=False), chunk_id),
            )
            updated += 1
        if updated:
            conn.commit()
    if updated:
        logger.info("Repaired public source URLs rows=%d", updated)
    return updated


def warm_index() -> int:
    """Load all KB vectors into RAM (numpy) once — turns 12s scans into <50ms."""
    global _INDEX
    if not SQLITE_KB_PATH.exists():
        return 0
    import numpy as np

    try:
        repair_public_source_urls()
    except Exception:
        logger.exception("SQLite KB public URL repair failed; continuing with stored URLs")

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

    from rag.urls import rewrite_chunk_metadata

    contents: list[str] = []
    metas: list[dict[str, Any]] = []
    vectors: list[list[float]] = []
    for content, meta_json, emb_json in rows:
        contents.append(content)
        try:
            metas.append(rewrite_chunk_metadata(json.loads(meta_json)))
        except Exception:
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
        try:
            from rag.urls import rewrite_chunk_metadata

            meta = rewrite_chunk_metadata(json.loads(meta_json))
        except Exception:
            meta = json.loads(meta_json)
        scored.append(
            {
                "content": content,
                "metadata": meta,
                "score": score,
            }
        )
    scored.sort(key=lambda x: x["score"], reverse=True)
    return scored[:top_k]


_LEXICAL_STOP = frozenset(
    {
        "the",
        "and",
        "for",
        "this",
        "that",
        "with",
        "from",
        "what",
        "when",
        "where",
        "which",
        "about",
        "please",
        "give",
        "tell",
        "document",
        "file",
        "pdf",
        "page",
        "link",
        "url",
        "official",
        "website",
        "ncgtc",
    }
)
_DISTINCTIVE_DOC_TOKENS = frozenset(
    {
        "isms",
        "privacy",
        "ucf",
        "ulb",
        "crgss",
        "mcgs",
        "msme",
        "eclgs",
        "cgss",
        "cgsmf",
        "cgfmu",
        "cgssi",
        "cgsel",
        "crgftlih",
        "crgss",
        "cgfssd",
        "cgfsd",
        "cgse",
        "gfcd",
        "mli",
        "mlis",
        "seoe",
        "caece",
        "eclgs5",
        "cgfsi",
        "whatsnew",
        "circular",
        "circulars",
    }
)


_MONTH_ALIASES = {
    "january": "jan",
    "february": "feb",
    "march": "mar",
    "april": "apr",
    "june": "jun",
    "july": "jul",
    "august": "aug",
    "september": "sep",
    "october": "oct",
    "november": "nov",
    "december": "dec",
}


def lexical_document_hits(query: str, *, top_k: int = 8) -> list[dict[str, Any]]:
    """Find official PDFs whose filename/URL tokens match the user query."""
    with _index_lock:
        index = _INDEX
    if index is None:
        warm_index()
        with _index_lock:
            index = _INDEX
    if index is None:
        return []

    q_tokens = {
        t
        for t in re.findall(r"[a-z0-9]{3,}", (query or "").lower())
        if t not in _LEXICAL_STOP
    }
    for month, alias in _MONTH_ALIASES.items():
        if month in q_tokens:
            q_tokens.add(alias)
    if not q_tokens:
        return []

    best_by_url: dict[str, tuple[int, int, int, float, int]] = {}
    metas: list[dict[str, Any]] = index["metas"]
    for i, meta in enumerate(metas):
        url = str(meta.get("source_url") or meta.get("url") or "")
        title = str(meta.get("title") or "")
        parent = str(meta.get("parent_url") or "")
        scheme = str(meta.get("scheme_code") or "")
        blob = (
            f"{title} {url} {parent} {scheme}"
            .lower()
            .replace("_", " ")
            .replace("-", " ")
            .replace("/", " ")
        )
        hits = 0
        for token in q_tokens:
            if re.search(rf"\b{re.escape(token)}\b", blob):
                hits += 1
        distinctive_tokens = q_tokens & _DISTINCTIVE_DOC_TOKENS
        distinctive = bool(distinctive_tokens) and any(
            re.search(rf"\b{re.escape(t)}\b", blob) for t in distinctive_tokens
        )
        if hits < 2 and not (distinctive and hits >= 1):
            continue
        is_pdf = url.lower().endswith(".pdf")
        score = min(0.94, 0.80 + 0.03 * hits + (0.04 if distinctive else 0.0) + (0.03 if is_pdf else 0.0))
        key = url or str(i)
        rank = (hits, 1 if is_pdf else 0, 1 if distinctive else 0, score, i)
        prev = best_by_url.get(key)
        if prev is None or rank[:3] > prev[:3]:
            best_by_url[key] = rank

    ranked = sorted(best_by_url.values(), reverse=True)
    out: list[dict[str, Any]] = []
    for hits, _pdf, _dist, score, i in ranked[: max(1, int(top_k))]:
        out.append(
            {
                "content": index["contents"][int(i)],
                "metadata": metas[int(i)],
                "score": float(score),
            }
        )
    return out


def hits_for_scheme_docs(
    scheme_codes: list[str] | tuple[str, ...],
    *,
    top_k: int = 8,
) -> list[dict[str, Any]]:
    """Return official PDF/DOCX chunks tagged with the given scheme codes."""
    codes = [str(c).strip().upper() for c in scheme_codes if str(c).strip()]
    if not codes:
        return []
    with _index_lock:
        index = _INDEX
    if index is None:
        warm_index()
        with _index_lock:
            index = _INDEX
    if index is None:
        return []

    codes_l = [c.lower() for c in codes]
    metas: list[dict[str, Any]] = index["metas"]
    best_by_url: dict[str, tuple[int, float, int]] = {}
    for i, meta in enumerate(metas):
        url = str(meta.get("source_url") or meta.get("url") or "")
        parent = str(meta.get("parent_url") or "")
        code = str(meta.get("scheme_code") or "").strip().upper()
        kind = str(meta.get("source_type") or "").lower()
        is_doc = kind.startswith("linked_") or url.lower().endswith((".pdf", ".docx", ".doc"))
        if not is_doc:
            continue
        blob = f"{url} {parent} {code}".lower()
        matched = False
        if code and code.lower() in codes_l:
            matched = True
        elif any(f"/product-details/{c}/" in blob for c in codes_l):
            matched = True
        if not matched:
            continue
        score = 0.93 if url.lower().endswith(".pdf") else 0.90
        key = url or str(i)
        rank = (1 if url.lower().endswith(".pdf") else 0, score, i)
        prev = best_by_url.get(key)
        if prev is None or rank[0] > prev[0]:
            best_by_url[key] = rank

    ranked = sorted(best_by_url.values(), reverse=True)
    out: list[dict[str, Any]] = []
    for _pdf, score, i in ranked[: max(1, int(top_k))]:
        out.append(
            {
                "content": index["contents"][int(i)],
                "metadata": metas[int(i)],
                "score": float(score),
            }
        )
    return out


def patch_doc_hierarchy(docs: list[dict[str, Any]]) -> int:
    """Write parent_url / scheme_code onto existing KB chunks without re-embedding."""
    if not SQLITE_KB_PATH.exists() or not docs:
        return 0
    from rag.urls import canonical_public_url, rewrite_chunk_metadata, scheme_code_from_url

    by_url: dict[str, dict[str, Any]] = {}
    for rec in docs:
        url = canonical_public_url(str(rec.get("url") or ""))
        if not url:
            continue
        by_url[url] = rec

    updated = 0
    with sqlite3.connect(str(SQLITE_KB_PATH)) as conn:
        _init(conn)
        rows = conn.execute(
            """
            SELECT id, source_url, metadata_json
            FROM kb_chunks
            WHERE collection = ?
            """,
            (COLLECTION,),
        ).fetchall()
        for chunk_id, source_url, meta_json in rows:
            try:
                meta = json.loads(meta_json)
            except Exception:
                continue
            url = canonical_public_url(str(meta.get("source_url") or source_url or ""))
            rec = by_url.get(url)
            if rec is None:
                continue
            parent = canonical_public_url(str(rec.get("parent_url") or "")) or str(
                rec.get("parent_url") or ""
            )
            code = str(rec.get("scheme_code") or "").strip().upper() or scheme_code_from_url(
                url, parent_url=parent
            )
            if not parent:
                code = str(rec.get("scheme_code") or "").strip().upper()
            title = str(rec.get("title") or meta.get("title") or "")
            changed = False
            if (meta.get("parent_url") or "") != parent:
                meta["parent_url"] = parent
                changed = True
            if (meta.get("scheme_code") or "") != code:
                meta["scheme_code"] = code
                changed = True
            if title and meta.get("title") != title:
                meta["title"] = title
                changed = True
            if not changed:
                continue
            rewritten = rewrite_chunk_metadata(meta)
            conn.execute(
                """
                UPDATE kb_chunks
                SET metadata_json = ?
                WHERE id = ?
                """,
                (json.dumps(rewritten, ensure_ascii=False), chunk_id),
            )
            updated += 1
        if updated:
            conn.commit()
    if updated:
        logger.info("Patched document hierarchy on %d KB chunks", updated)
        invalidate_index()
    return updated


def hits_for_url_substr(
    needles: list[str] | tuple[str, ...],
    *,
    top_k: int = 6,
    one_per_url: bool = True,
) -> list[dict[str, Any]]:
    """Return KB chunks whose source URL contains any of the given substrings.

    One chunk per URL by default (HTML pages first) so Organization / Careers /
    product pins are not drowned by PDFs. Pass one_per_url=False to keep every
    matching chunk (used for the all-schemes overview list).
    """
    needles_l = [n.lower() for n in needles if n]
    if not needles_l:
        return []
    with _index_lock:
        index = _INDEX
    if index is None:
        warm_index()
        with _index_lock:
            index = _INDEX
    if index is None:
        return []

    metas: list[dict[str, Any]] = index["metas"]
    ranked_idxs: list[tuple[int, int, int, int]] = []
    best_by_url: dict[str, tuple[int, int, int, int]] = {}
    for i, meta in enumerate(metas):
        url = str(meta.get("source_url") or meta.get("url") or "").lower()
        if not url or not any(n in url for n in needles_l):
            continue
        source_type = str(meta.get("source_type") or "")
        html_rank = 0 if source_type in {"html_page", "curated_page"} else 1
        pdf_rank = 1 if url.endswith(".pdf") else 0
        specificity = sum(1 for n in needles_l if n in url)
        rank = (pdf_rank, html_rank, -specificity, i)
        if one_per_url:
            prev = best_by_url.get(url)
            if prev is None or rank[:3] < prev[:3]:
                best_by_url[url] = rank
        else:
            ranked_idxs.append(rank)

    if one_per_url:
        ranked_idxs = list(best_by_url.values())
    ranked = sorted(ranked_idxs)
    out: list[dict[str, Any]] = []
    for _pdf, _html, _spec, i in ranked[: max(1, int(top_k))]:
        url = str(metas[int(i)].get("source_url") or metas[int(i)].get("url") or "").lower()
        specificity = sum(1 for n in needles_l if n in url)
        score = min(0.97, 0.90 + 0.03 * specificity)
        out.append(
            {
                "content": index["contents"][int(i)],
                "metadata": metas[int(i)],
                "score": score,
            }
        )
    return out


def chunks_for_urls(
    urls: list[str] | tuple[str, ...],
    *,
    top_k: int = 16,
) -> list[dict[str, Any]]:
    """All KB chunks whose source URL is in `urls`, longest first (for MLI name lists)."""
    wanted = {str(u).strip().lower().rstrip("/") for u in urls if str(u).strip()}
    if not wanted:
        return []
    with _index_lock:
        index = _INDEX
    if index is None:
        warm_index()
        with _index_lock:
            index = _INDEX
    if index is None:
        return []
    ranked: list[tuple[int, int]] = []
    metas: list[dict[str, Any]] = index["metas"]
    contents: list[str] = index["contents"]
    for i, meta in enumerate(metas):
        url = str(meta.get("source_url") or meta.get("url") or "").strip().lower().rstrip("/")
        if url not in wanted:
            continue
        ranked.append((len(contents[i] or ""), i))
    ranked.sort(reverse=True)
    out: list[dict[str, Any]] = []
    for _n, i in ranked[: max(1, int(top_k))]:
        out.append(
            {
                "content": contents[int(i)],
                "metadata": metas[int(i)],
                "score": 0.97,
            }
        )
    return out


def enumerate_policy_documents() -> list[dict[str, Any]]:
    """Every unique published policy PDF (Policies / ISMS / CSR / RTI), uncapped."""
    needles = (
        "/pdf/policies/",
        "/isms",
        "information_security",
        "privacy_policy",
        "corporate_social",
        "corporate-social",
        "right-information",
        "/content/policies",
    )
    by_url: dict[str, dict[str, Any]] = {}
    try:
        from config import DOWNLOADED_DOCS_DIR, DOWNLOADED_DOCS_INDEX_PATH
        from ingestion.doc_store import DocStore
        from rag.urls import canonical_public_url, citation_title

        store = DocStore(DOWNLOADED_DOCS_INDEX_PATH, DOWNLOADED_DOCS_DIR)
        for rec in store.all_docs():
            url = canonical_public_url(str(rec.get("url") or ""))
            blob = f"{url} {rec.get('title') or ''}".lower()
            if not url.lower().endswith((".pdf", ".docx", ".doc")):
                continue
            if not any(n in blob for n in needles):
                continue
            by_url[url] = {
                "title": citation_title(str(rec.get("title") or ""), url),
                "url": url,
            }
    except Exception:
        logger.exception("enumerate_policy_documents: doc store read failed")

    with _index_lock:
        index = _INDEX
    if index is None:
        warm_index()
        with _index_lock:
            index = _INDEX
    if index is not None:
        try:
            from rag.urls import canonical_public_url, citation_title
        except Exception:
            canonical_public_url = lambda u: u  # type: ignore[assignment]
            citation_title = lambda t, u: t or u  # type: ignore[assignment]
        for meta in index["metas"]:
            url = canonical_public_url(
                str(meta.get("source_url") or meta.get("url") or "")
            )
            blob = f"{url} {meta.get('title') or ''}".lower()
            if not url.lower().endswith((".pdf", ".docx", ".doc")):
                continue
            if not any(n in blob for n in needles):
                continue
            title = citation_title(str(meta.get("title") or ""), url)
            prev = by_url.get(url)
            if prev is None:
                by_url[url] = {"title": title, "url": url}
            elif title and len(title) > len(str(prev.get("title") or "")):
                prev["title"] = title

    out = list(by_url.values())
    out.sort(key=lambda row: (str(row.get("title") or "").lower(), row.get("url") or ""))
    return out


_SCHEME_CODE_EQ = {
    "crgftlih": "crgfslih",
    "cgsmfi": "mfi",
    "cgssi": "cgfsi",
    "cgsel": "cgfel",
}


def _norm_scheme_code(code: str) -> str:
    c = (code or "").strip().lower()
    return _SCHEME_CODE_EQ.get(c, c)


def _record_matches_scheme(meta: dict[str, Any], codes_l: list[str]) -> bool:
    url = str(meta.get("source_url") or meta.get("url") or "").lower()
    parent = str(meta.get("parent_url") or "").lower()
    code = _norm_scheme_code(str(meta.get("scheme_code") or ""))
    title = str(meta.get("title") or "").lower()
    wanted = {_norm_scheme_code(c) for c in codes_l}
    if code:
        return code in wanted
    blob = f"{url} {parent} {title}"
    return any(
        f"/product-details/{c}/" in blob or f"_{c}_" in blob or f"/{c}_" in blob
        or re.search(rf"\b{re.escape(c)}\b", title)
        for c in codes_l
    )


def enumerate_scheme_documents(
    scheme_codes: list[str] | tuple[str, ...],
) -> list[dict[str, Any]]:
    """Every unique downloadable document for the scheme(s) — not a similarity top-K."""
    codes = [str(c).strip().upper() for c in scheme_codes if str(c).strip()]
    if not codes:
        return []
    codes_l = [c.lower() for c in codes]
    by_url: dict[str, dict[str, Any]] = {}

    try:
        from config import DOWNLOADED_DOCS_DIR, DOWNLOADED_DOCS_INDEX_PATH
        from ingestion.doc_store import DocStore
        from rag.urls import canonical_public_url, citation_title

        store = DocStore(DOWNLOADED_DOCS_INDEX_PATH, DOWNLOADED_DOCS_DIR)
        for rec in store.all_docs():
            if not _record_matches_scheme(rec, codes_l):
                continue
            url = canonical_public_url(str(rec.get("url") or ""))
            if not url.lower().endswith((".pdf", ".docx", ".doc")):
                continue
            embedded = bool(rec.get("extracted_hash")) and rec.get(
                "extracted_hash"
            ) == rec.get("content_hash")
            by_url[url] = {
                "title": citation_title(str(rec.get("title") or ""), url),
                "url": url,
                "scheme_code": str(rec.get("scheme_code") or "").upper(),
                "parent_url": canonical_public_url(str(rec.get("parent_url") or "")),
                "embedded": embedded,
                "source_type": str(rec.get("doc_type") or "pdf"),
                "local_path": str(rec.get("local_path") or ""),
            }
    except Exception:
        logger.exception("enumerate_scheme_documents: doc store read failed")

    with _index_lock:
        index = _INDEX
    if index is None:
        warm_index()
        with _index_lock:
            index = _INDEX
    if index is not None:
        try:
            from rag.urls import canonical_public_url, citation_title
        except Exception:
            canonical_public_url = lambda u: u  # type: ignore[assignment]
            citation_title = lambda t, u: t or u  # type: ignore[assignment]
        for meta in index["metas"]:
            if not _record_matches_scheme(meta, codes_l):
                continue
            url = canonical_public_url(
                str(meta.get("source_url") or meta.get("url") or "")
            )
            low = url.lower()
            kind = str(meta.get("source_type") or "").lower()
            is_doc = kind.startswith("linked_") or low.endswith(
                (".pdf", ".docx", ".doc")
            )
            if not is_doc:
                continue
            prev = by_url.get(url)
            title = citation_title(str(meta.get("title") or ""), url)
            if prev is None:
                by_url[url] = {
                    "title": title,
                    "url": url,
                    "scheme_code": str(meta.get("scheme_code") or "").upper(),
                    "parent_url": canonical_public_url(
                        str(meta.get("parent_url") or "")
                    ),
                    "embedded": True,
                    "source_type": kind or "linked_pdf",
                }
            elif title and (
                not prev.get("title") or prev["title"].lower().endswith(".pdf")
            ):
                prev["title"] = title

    out = list(by_url.values())
    out.sort(key=lambda row: (str(row.get("title") or "").lower(), row.get("url") or ""))
    return out


def upsert_source(
    docs: list[Any],
    ids: list[str],
    *,
    source_url: str,
    refresh_index: bool = True,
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
    if refresh_index:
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
