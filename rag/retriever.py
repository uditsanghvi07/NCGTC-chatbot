"""Retriever with scoped multi-source search + measured grounding gate.

Knowledge base: prefers SQLite KB (in-memory index) when populated.
"""

from __future__ import annotations

import logging
import re
from typing import Any

from dotenv import load_dotenv

from config import (
    CHROMA_DIR,
    COLLECTION_NAME,
    EMBEDDING_MODEL,
    GROUNDING_SCORE_MARGIN,
    PROJECT_ROOT,
    RETRIEVE_SCORE_THRESHOLD,
    RETRIEVE_TOP_K,
    UPLOAD_RETRIEVE_SCORE_THRESHOLD,
)
from rag.recency import (
    ceo_role_boost,
    filter_stale_leadership_chunks,
    historical_year_sort_key,
    is_current_fact_query,
    is_historical_query,
    leadership_expanded_queries,
    recency_sort_key,
    requested_year,
)
from rag.types import RetrievedChunk

logger = logging.getLogger("ncgtc.rag.retriever")

_vectorstore = None

# Common employee typos / shorthand → canonical tokens (applied before matching).
_TYPO_FIXES: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"(?i)\bexpalin\b"), "explain"),
    (re.compile(r"(?i)\bexplian\b"), "explain"),
    (re.compile(r"(?i)\bexpln\b"), "explain"),
    (re.compile(r"(?i)\bexplan\b"), "explain"),
    (re.compile(r"(?i)\bsumrise\b"), "summarize"),
    (re.compile(r"(?i)\bsumarize\b"), "summarize"),
    (re.compile(r"(?i)\bsumary\b"), "summary"),
    (re.compile(r"(?i)\bdetais\b"), "details"),
    (re.compile(r"(?i)\bdeatils\b"), "details"),
    (re.compile(r"(?i)\bdetial\b"), "detail"),
    (re.compile(r"(?i)\binovice\b"), "invoice"),
    (re.compile(r"(?i)\binvoce\b"), "invoice"),
    (re.compile(r"(?i)\binvois\b"), "invoice"),
    (re.compile(r"(?i)\bamont\b"), "amount"),
    (re.compile(r"(?i)\bamout\b"), "amount"),
    (re.compile(r"(?i)\btotl\b"), "total"),
    (re.compile(r"(?i)\btota\b"), "total"),
    (re.compile(r"(?i)\bmeny\b"), "many"),
    (re.compile(r"(?i)\bbout\b"), "about"),
    (re.compile(r"(?i)\babot\b"), "about"),
    (re.compile(r"(?i)\bguarntee\b"), "guarantee"),
    (re.compile(r"(?i)\bgaurantee\b"), "guarantee"),
    (re.compile(r"(?i)\bgarantee\b"), "guarantee"),
    (re.compile(r"(?i)\beligiblty\b"), "eligibility"),
    (re.compile(r"(?i)\beligiblity\b"), "eligibility"),
    (re.compile(r"(?i)\bwat\b"), "what"),
    (re.compile(r"(?i)\bwha\b"), "what"),
    (re.compile(r"(?i)\bwht\b"), "what"),
    (re.compile(r"(?i)\bpls\b"), "please"),
    (re.compile(r"(?i)\bplz\b"), "please"),
    (re.compile(r"(?i)\bcheif\b"), "chief"),
    (re.compile(r"(?i)\bexcuiteve\b"), "executive"),
    (re.compile(r"(?i)\bexcutive\b"), "executive"),
    (re.compile(r"(?i)\bexecutve\b"), "executive"),
    (re.compile(r"(?i)\boffcicer\b"), "officer"),
    (re.compile(r"(?i)\bofficier\b"), "officer"),
    (re.compile(r"(?i)\bdocumnet\b"), "document"),
    (re.compile(r"(?i)\bdocuemnt\b"), "document"),
    (re.compile(r"(?i)\bdocumetn\b"), "document"),
    (re.compile(r"(?i)\battched\b"), "attached"),
    (re.compile(r"(?i)\batached\b"), "attached"),
    (re.compile(r"(?i)\buplod(ed)?\b"), "uploaded"),
    # "dis/dese/this" as this — Hindi-English typing
    (re.compile(r"(?i)\bdis\b"), "this"),
    (re.compile(r"(?i)\bdese\b"), "this"),
    (re.compile(r"(?i)\bths\b"), "this"),
    (re.compile(r"(?i)\bhow\s*2\b"), "how to"),
    (re.compile(r"(?i)\bnamste\b"), "namaste"),
    (re.compile(r"(?i)\bnamastay\b"), "namaste"),
    (re.compile(r"(?i)\bnamastae\b"), "namaste"),
    (re.compile(r"(?i)\bkese\b"), "kaise"),
    (re.compile(r"(?i)\bhlo\b"), "hello"),
]

# Soften chatty follow-ups: "ok and coo?", "and ceo?", "what about cfo"
_FOLLOWUP_FILLER_RE = re.compile(
    r"(?is)^\s*("
    r"(ok(ay)?|alright|sure|thanks|thank\s*you|got\s*it|cool|nice|yes|yeah|yep|hmm+)"
    r"[\s,!.]*)+"
    r"(and|also|then|so|but)?\s*"
)
_LEADING_ALSO_RE = re.compile(
    r"(?is)^\s*(and|also|then|so|what\s+about|how\s+about|about|for)\s+"
)
_BARE_ROLE_RE = re.compile(
    r"(?is)^\s*(the\s+)?"
    r"(?P<role>"
    r"ceo|coo|cfo|cto|cio|cro|md|cs|chairman|chairperson|"
    r"company\s+secretary|chief\s+executive(\s+officer)?|"
    r"chief\s+operating(\s+officer)?|chief\s+financial(\s+officer)?|"
    r"managing\s+director|whole[-\s]?time\s+director"
    r")\s*\??\s*$"
)


def normalize_user_query(query: str) -> str:
    """Fix typos/shorthand and expand short role follow-ups for retrieval."""
    q = (query or "").strip()
    if not q:
        return ""
    for pattern, repl in _TYPO_FIXES:
        q = pattern.sub(repl, q)
    q = re.sub(r"\s+", " ", q).strip()

    # "ok and coo ?" / "and ceo?" → bare role, then expand.
    stripped = _FOLLOWUP_FILLER_RE.sub("", q).strip(" ,.!?;:")
    stripped = _LEADING_ALSO_RE.sub("", stripped).strip(" ,.!?;:")
    if stripped:
        q = stripped

    m = _BARE_ROLE_RE.match(q)
    if m:
        role = re.sub(r"\s+", " ", m.group("role").strip().lower())
        role_map = {
            "cs": "company secretary",
            "md": "managing director",
            "ceo": "ceo",
            "coo": "coo",
            "cfo": "cfo",
        }
        role = role_map.get(role, role)
        q = f"who is the {role} of NCGTC"

    return q.strip()


# User is clearly asking about an attached/uploaded file — prefer session scope.
_DOC_REF_RE = re.compile(
    r"(?is)\b("
    r"(this|the|my|attached|uploaded|new|newest|latest|recent|current|"
    r"previous|earlier|old|older|other|first|second|last)\s+"
    r"(file|document|pdf|docx|doc|csv|txt|attachment|data|dataset|sheet|invoice|one|upload)|"
    r"(new|newest|latest|recent)\s+(pdf|docx|doc|csv|file|document|upload)|"
    r"(previous|earlier|old|older)\s+(pdf|docx|doc|csv|file|document|upload|one)|"
    r"(explain|summarize|summarise|describe|overview|details?|detail)\s*"
    r"(is\s+|of\s+|for\s+)?(the\s+|this\s+|that\s+|my\s+|new\s+|previous\s+)?"
    r"(file|document|pdf|it|docx|csv|data|dataset|invoice|one|upload)|"
    r"summary\s+(is\s+|of\s+|for\s+|about\s+)?(the\s+|this\s+|that\s+|my\s+|new\s+|previous\s+)?"
    r"(file|document|pdf|it|docx|csv|data|dataset|invoice|one|upload)|"
    r"(please\s+)?(explain|summarize|describe)\s*(the\s+|this\s+|that\s+|attached\s+|uploaded\s+|new\s+)?"
    r"(file|document|pdf|docx|csv|invoice)?|"
    r"what('?s| is)\s+(in\s+)?(the\s+|this\s+|that\s+|new\s+)?(file|document|pdf|this|that|data|dataset|csv|invoice)|"
    r"what\s+is\s+(this|that)|"
    r"about\s+(the\s+|this\s+|that\s+|the\s+new\s+|my\s+)?(file|document|pdf|attachment|data|csv|sales|invoice|one)|"
    r"(details?|info|information|summary)\s+(of|about|on|for|is)\s+"
    r"(the\s+|this\s+|that\s+|my\s+|new\s+|previous\s+)?(file|document|pdf|docx|csv|invoice|attachment|upload|one)|"
    r"from\s+(the\s+|this\s+|that\s+|new\s+|previous\s+)?(file|document|pdf|upload|csv|data|dataset|invoice)|"
    r"(how\s+many|number\s+of|count)\s+(rows?|columns?|records?|entries|lines?)|"
    r"(rows?|columns?)\s+(in|of)\s+(this|the|my)?\s*(data|dataset|file|csv|sheet)?|"
    r"(this|the|my|that)\s+(data|dataset|csv|sales\s+data|invoice|pdf|document|file|one)|"
    r"sales\s+data|"
    r"\binvoice\b|"
    r"(in|into)\s+\d+\s+(lines?|points?|bullets?)|"
    r"\d+\s+(lines?|points?|bullets?)"
    r")\b"
)

# Bare / short asks that should bind to the latest upload when one exists.
_SUMMARIZE_RE = re.compile(
    r"(?is)^\s*("
    r"explain|summarize|summarise|summary|overview|describe|details?|"
    r"break\s*down|key\s+points?|what\s+is\s+(this|that)|tell\s+me\s+about\s+(this|it)|"
    r"please\s+(explain|summarize|describe)|"
    r"new\s+(document|file|pdf|docx|upload)|"
    r"summary\s+(is|of|for)\s+(that|this|the|my)?\s*(document|file|pdf|one)?"
    r")\b|"
    r"\b(explain|summarize|summarise|summary|overview|describe|details?|"
    r"break\s*down|key\s+points?)\b"
)

# Explicit previous vs latest document selection in multi-upload chats.
_PREVIOUS_DOC_RE = re.compile(
    r"(?is)\b("
    r"previous|earlier|old|older|prior|first|before|last\s+time|"
    r"the\s+other\s+(file|document|pdf|one)|other\s+(file|document|pdf)"
    r")\b"
)
_LATEST_DOC_RE = re.compile(
    r"(?is)\b("
    r"new|newest|latest|recent|just\s+uploaded|newly\s+uploaded|"
    r"current\s+(file|document|pdf)|this\s+(new\s+)?(file|document|pdf|one)|"
    r"the\s+new\s+(file|document|pdf|one)"
    r")\b"
)

_NCGTC_TOPIC_RE = re.compile(
    r"(?i)\b(ncgtc|eclgs|cgtmse|credit\s+guarantee|scheme|eligibility|"
    r"guarantee\s+fee|mli|msme)\b"
)

_DATA_ASK_RE = re.compile(
    r"(?is)\b("
    r"row|rows|column|columns|csv|dataset|data\s*set|sales|invoice|records?|"
    r"how\s+many|count|total|average|sum|mean|max|min|amount|pdf|docx"
    r")\b"
)

# Very short post-upload asks with no scheme keywords → treat as about the file.
_VAGUE_POST_UPLOAD_RE = re.compile(
    r"(?is)^\s*("
    r"this|that|it|file|document|pdf|csv|docx|doc|data|"
    r"new\s+(document|file|pdf|docx|one)|"
    r"previous\s+(document|file|pdf|docx|one)|"
    r"explain|summarize|summary|overview|describe|details?|"
    r"what\s+is\s+(this|that|it)|tell\s+me|"
    r"please\s+\w+"
    r")[\w\s.,?!'\"-]{0,80}$"
)


def wants_previous_document(query: str) -> bool:
    q = normalize_user_query(query)
    if not q:
        return False
    # "new/latest" wins over "previous" if both somehow appear.
    if _LATEST_DOC_RE.search(q) and not re.search(
        r"(?i)\b(previous|earlier|old|older|prior)\b", q
    ):
        return False
    return bool(_PREVIOUS_DOC_RE.search(q))


def wants_latest_document(query: str) -> bool:
    q = normalize_user_query(query)
    if not q:
        return False
    if wants_previous_document(q):
        return False
    return bool(_LATEST_DOC_RE.search(q))


def _chunk_doc_key(chunk: RetrievedChunk) -> str:
    meta = chunk.metadata or {}
    return str(meta.get("doc_id") or meta.get("filename") or "").strip()


def _chunk_uploaded_at(chunk: RetrievedChunk) -> str:
    return str((chunk.metadata or {}).get("uploaded_at") or "")


def select_focus_doc_id(chunks: list[RetrievedChunk], query: str) -> str:
    """
    Pick which session upload to answer from.

    Default: newest upload (by uploaded_at).
    Explicit filename tokens in the query beat recency.
    "previous/old/earlier" → second-newest (or oldest match).
    """
    if not chunks:
        return ""

    by_doc: dict[str, list[RetrievedChunk]] = {}
    for c in chunks:
        key = _chunk_doc_key(c)
        if not key:
            continue
        by_doc.setdefault(key, []).append(c)
    if not by_doc:
        return ""

    # Rank docs by newest upload first.
    ranked = sorted(
        by_doc.items(),
        key=lambda kv: max(_chunk_uploaded_at(c) for c in kv[1]),
        reverse=True,
    )

    # Strongest signal: filename / title tokens appear in the user query.
    best_bonus = -1.0
    best_key = ""
    best_uploaded = ""
    for doc_id, group in ranked:
        meta = group[0].metadata or {}
        bonus = _filename_overlap_bonus(query, meta)
        uploaded = max(_chunk_uploaded_at(c) for c in group)
        if bonus > best_bonus or (bonus == best_bonus and uploaded > best_uploaded):
            best_bonus = bonus
            best_key = doc_id
            best_uploaded = uploaded
    if best_bonus > 0 and best_key:
        return best_key

    if wants_previous_document(query) and len(ranked) >= 2:
        # Second-newest is the usual "previous document" after a new upload.
        return ranked[1][0]

    # Default (and "new document" / "this file"): newest upload.
    return ranked[0][0]


def is_document_referential(query: str, session_id: str | None = None) -> bool:
    q = normalize_user_query(query)
    if not q:
        return False
    if _DOC_REF_RE.search(q):
        return True

    has_uploads = False
    if session_id:
        try:
            from documents.vectorstore import session_has_uploads

            has_uploads = session_has_uploads(session_id)
        except Exception:
            has_uploads = False

    if not has_uploads:
        return False

    # After an upload: treat summarize/explain (incl. typos) and data questions
    # as document-scoped unless they clearly ask an NCGTC website topic.
    if _NCGTC_TOPIC_RE.search(q) and not _DATA_ASK_RE.search(q):
        return False
    if _SUMMARIZE_RE.search(q) or _DATA_ASK_RE.search(q):
        return True
    # Short/vague employee phrasing with a file already attached in this chat.
    tokens = q.split()
    if len(tokens) <= 10 and _VAGUE_POST_UPLOAD_RE.search(q) and not _NCGTC_TOPIC_RE.search(q):
        return True
    return False


def is_summarize_request(query: str) -> bool:
    q = normalize_user_query(query)
    return bool(
        _SUMMARIZE_RE.search(q)
        or _DOC_REF_RE.search(q)
        or _DATA_ASK_RE.search(q)
    )


def _filename_overlap_bonus(query: str, metadata: dict[str, Any] | None) -> float:
    """Boost chunks whose filename tokens appear in the user query (e.g. sales)."""
    meta = metadata or {}
    filename = str(meta.get("filename") or meta.get("title") or "").lower()
    if not filename:
        return 0.0
    q_tokens = {
        t
        for t in re.findall(r"[a-z0-9]+", (query or "").lower())
        if len(t) > 2 and t not in {"the", "this", "that", "file", "document", "data", "what", "how"}
    }
    if not q_tokens:
        return 0.0
    hits = sum(1 for t in q_tokens if t in filename)
    return min(0.15, 0.05 * hits)

def _ensure_env() -> None:
    load_dotenv(PROJECT_ROOT / ".env")


def _get_vectorstore():
    global _vectorstore
    if _vectorstore is not None:
        return _vectorstore

    _ensure_env()
    from langchain_chroma import Chroma
    from langchain_openai import OpenAIEmbeddings

    embeddings = OpenAIEmbeddings(model=EMBEDDING_MODEL)
    _vectorstore = Chroma(
        collection_name=COLLECTION_NAME,
        embedding_function=embeddings,
        persist_directory=str(CHROMA_DIR),
    )
    return _vectorstore


def reset_vectorstore_cache() -> None:
    global _vectorstore
    _vectorstore = None


def warm_up() -> None:
    try:
        from ingestion import sqlite_kb

        n = sqlite_kb.warm_index()
        if n > 0:
            logger.info("rag.retriever: SQLite KB warm-up index vectors=%d", n)
        try:
            from documents.vectorstore import warm_upload_index

            u = warm_upload_index()
            logger.info("rag.retriever: upload warm-up index vectors=%d", u)
        except Exception:
            logger.exception("rag.retriever: upload index warm-up failed")
        if n > 0:
            return
        _get_vectorstore()
        logger.info("rag.retriever: vectorstore warm-up complete")
    except Exception:
        logger.exception("rag.retriever: warm-up failed (will retry lazily on first query)")


def _normalize_score(raw_score: float) -> float:
    try:
        score = float(raw_score)
    except (TypeError, ValueError):
        return 0.0
    if score < 0:
        return 0.0
    if score > 1.0:
        return 1.0 / (1.0 + score)
    return score


def _is_upload_chunk(chunk: RetrievedChunk) -> bool:
    meta = chunk.metadata or {}
    if meta.get("filename") or meta.get("doc_id"):
        return True
    scope = str(meta.get("scope") or "").lower()
    return scope == "session"


def apply_grounding_gate(
    chunks: list[RetrievedChunk],
    *,
    score_threshold: float = RETRIEVE_SCORE_THRESHOLD,
    margin: float = GROUNDING_SCORE_MARGIN,
    upload_threshold: float = UPLOAD_RETRIEVE_SCORE_THRESHOLD,
    prefer_uploads: bool = False,
    prefer_current: bool = False,
    session_id: str | None = None,
) -> tuple[bool, list[RetrievedChunk]]:
    """
    Pass if best score clears the measured website threshold, OR if an uploaded
    / session chunk clears the (more lenient) upload threshold — so questions
    about an attached PDF are not fail-closed just because cosine similarity
    for "explain the file" is naturally lower than a crisp NCGTC fact query.

    When prefer_current=True (who-is / current leadership), preserve the
    incoming recency order and use a wider score window so fresher but
    slightly lower-similarity directory pages are not dropped in favor of
    older AGM appointment PDFs.
    """
    if not chunks:
        logger.info(
            "grounding_gate: no chunks — fail closed threshold=%.4f",
            score_threshold,
        )
        return False, []

    sid = (session_id or "").strip()
    upload_chunks = [c for c in chunks if _is_upload_chunk(c)]
    # When the user is asking about "the file" in a chat that has session uploads,
    # only those session-scoped chunks count — never an older global/admin upload.
    if prefer_uploads and sid:
        session_uploads = [
            c
            for c in upload_chunks
            if str((c.metadata or {}).get("scope") or "").lower() == "session"
            and str((c.metadata or {}).get("session_id") or "").strip() == sid
        ]
        if session_uploads:
            upload_chunks = session_uploads

    website_chunks = [c for c in chunks if not _is_upload_chunk(c)]

    best_overall = max(c.score for c in chunks)
    best_upload = max((c.score for c in upload_chunks), default=0.0)
    best_website = max((c.score for c in website_chunks), default=0.0)
    all_scores = [round(c.score, 4) for c in chunks]

    use_upload_path = False
    if upload_chunks and best_upload >= upload_threshold:
        if prefer_uploads or best_upload >= best_website - 0.05 or best_overall < score_threshold:
            use_upload_path = True

    if use_upload_path:
        floor = best_upload - margin
        accepted = [
            c for c in upload_chunks if c.score >= max(upload_threshold, floor)
        ]
        if not prefer_uploads:
            for c in website_chunks:
                if c.score >= score_threshold and c.score >= best_upload - margin:
                    accepted.append(c)
        accepted.sort(key=lambda c: c.score, reverse=True)
        logger.info(
            "grounding_gate: PASS(upload) best_upload=%.4f upload_threshold=%.4f "
            "prefer=%s session=%s accepted=%d scores=%s",
            best_upload,
            upload_threshold,
            prefer_uploads,
            sid[:36],
            len(accepted),
            all_scores,
        )
        return True, accepted

    # Current-fact path: softer pass + absolute floor (before hard threshold fail).
    # Short role asks ("coo?", "ok and cfo") often score below the website floor
    # until expansion/ranking runs — still allow them when candidates exist.
    if prefer_current:
        abs_floor = max(score_threshold * 0.7, score_threshold - 0.15, 0.25)
        if best_overall < abs_floor and not chunks:
            logger.info(
                "grounding_gate: FAIL(current) best=%.4f abs_floor=%.4f scores=%s",
                best_overall,
                abs_floor,
                all_scores,
            )
            return False, []
        accepted = [c for c in chunks if c.score >= abs_floor]
        if not accepted:
            accepted = list(chunks)
        logger.info(
            "grounding_gate: PASS(current) best=%.4f threshold=%.4f abs_floor=%.4f "
            "accepted=%d scores=%s",
            best_overall,
            score_threshold,
            abs_floor,
            len(accepted),
            all_scores,
        )
        return True, accepted

    if best_overall < score_threshold:
        logger.info(
            "grounding_gate: FAIL best=%.4f threshold=%.4f best_upload=%.4f scores=%s",
            best_overall,
            score_threshold,
            best_upload,
            all_scores,
        )
        return False, []

    floor = best_overall - margin
    accepted = [c for c in chunks if c.score >= max(score_threshold, floor)]
    accepted.sort(key=lambda c: c.score, reverse=True)
    logger.info(
        "grounding_gate: PASS best=%.4f threshold=%.4f margin=%.4f accepted=%d",
        best_overall,
        score_threshold,
        margin,
        len(accepted),
    )
    return True, accepted


def _search_website_kb(
    query: str,
    k: int,
    *,
    query_embedding: list[float] | None = None,
) -> list[RetrievedChunk]:
    from ingestion import sqlite_kb

    if sqlite_kb.count() > 0:
        hits = sqlite_kb.search(
            query, top_k=k, score_threshold=0.0, query_embedding=query_embedding
        )
        out: list[RetrievedChunk] = []
        for hit in hits:
            meta = dict(hit.get("metadata") or {})
            meta.setdefault("scope", "global")
            out.append(
                RetrievedChunk(
                    content=(hit.get("content") or "").strip(),
                    title=str(meta.get("title") or "").strip(),
                    url=str(meta.get("source_url") or meta.get("url") or "").strip(),
                    score=float(hit.get("score") or 0.0),
                    metadata=meta,
                )
            )
        return out

    store = _get_vectorstore()
    try:
        pairs = store.similarity_search_with_relevance_scores(query, k=k)
    except Exception:
        logger.exception("retrieve: chroma relevance search failed; trying score API")
        try:
            distance_pairs = store.similarity_search_with_score(query, k=k)
            pairs = [(doc, 1.0 / (1.0 + float(dist))) for doc, dist in distance_pairs]
        except Exception:
            logger.exception("retrieve: vector search failed for query=%r", query[:120])
            pairs = []

    out = []
    for doc, raw_score in pairs:
        score = _normalize_score(raw_score)
        meta = dict(doc.metadata or {})
        meta.setdefault("scope", "global")
        out.append(
            RetrievedChunk(
                content=(doc.page_content or "").strip(),
                title=str(meta.get("title") or "").strip(),
                url=str(
                    meta.get("source_url") or meta.get("url") or meta.get("source") or ""
                ).strip(),
                score=score,
                metadata=meta,
            )
        )
    return out


def retrieve(
    query: str,
    *,
    top_k: int = RETRIEVE_TOP_K,
    score_threshold: float = RETRIEVE_SCORE_THRESHOLD,
    vectorstore: Any | None = None,
    include_uploaded: bool = True,
    session_id: str | None = None,
    apply_gate: bool = True,
) -> list[RetrievedChunk]:
    raw = (query or "").strip()
    if not raw:
        logger.info("retrieve: empty query — returning no chunks")
        return []

    cleaned = normalize_user_query(raw)
    if cleaned != raw:
        logger.info("retrieve: normalized query %r -> %r", raw[:120], cleaned[:120])

    # Skip retrieval entirely for greetings / sensitive — graph also short-circuits,
    # but this keeps accidental direct retrieve() calls cheap.
    try:
        from rag.intent import quick_precheck

        pre = quick_precheck(cleaned)
        if pre in {"conversational", "sensitive"}:
            logger.info("retrieve: skip for intent=%s", pre)
            return []
    except Exception:
        pass

    k = max(1, int(top_k))
    prefer_uploads = is_document_referential(cleaned, session_id=session_id)
    summarize = is_summarize_request(cleaned)
    prefer_current = is_current_fact_query(cleaned) and not prefer_uploads
    historical = is_historical_query(cleaned)
    hist_year = requested_year(cleaned) if historical else None
    # Pull a wider candidate pool for leadership/current-fact asks so newer
    # directory pages can outrank older AGM appointment PDFs.
    search_k = max(k * 3, 12) if prefer_current else k
    accepted: list[RetrievedChunk] = []

    # For explain/summarize-the-document: load content-rich leading chunks from
    # the session upload(s). Vague queries otherwise retrieve empty PDF headers.
    if prefer_uploads and session_id and include_uploaded:
        # Always inject CSV overviews from parquet (row/column counts) so
        # "how many rows" works even for older CSV embeds that lack overview chunks.
        try:
            from documents.csv_structured import session_csv_overview_hits

            for hit in session_csv_overview_hits(session_id):
                meta = dict(hit.get("metadata") or {})
                title = str(
                    meta.get("filename") or meta.get("title") or "Uploaded document"
                ).strip()
                accepted.append(
                    RetrievedChunk(
                        content=(hit.get("content") or "").strip(),
                        title=title,
                        url="",
                        score=float(hit.get("score") or 0.99),
                        metadata=meta,
                    )
                )
        except Exception:
            logger.exception("retrieve: session_csv_overview_hits failed")

        # Row-count / columns asks only need the CSV overview — skip scanning
        # thousands of row chunks (big latency win on large CSVs).
        overview_only = bool(
            accepted
            and re.search(
                r"(?is)\b(how\s+many\s+rows?|number\s+of\s+rows?|row\s+count|"
                r"how\s+many\s+columns?|column\s+names?)\b",
                cleaned,
            )
        )

        if not overview_only:
            try:
                from documents.vectorstore import list_session_leading_chunks

                # Default: only the newest upload so a fresh attach is not mixed
                # with older invoice/PDF Q&A from the same session. Pull older
                # docs only when the user asks for previous/old or names a file.
                need_older = wants_previous_document(cleaned) or bool(
                    re.search(
                        r"(?i)\b[\w.-]+\.(pdf|docx?|csv|txt|xlsx?)\b",
                        cleaned,
                    )
                )
                leading = list_session_leading_chunks(
                    session_id,
                    per_doc=8,
                    max_total=max(k * 2, 12),
                    latest_only=not need_older,
                )
                for hit in leading:
                    meta = dict(hit.get("metadata") or {})
                    title = str(
                        meta.get("filename") or meta.get("title") or "Uploaded document"
                    ).strip()
                    accepted.append(
                        RetrievedChunk(
                            content=(hit.get("content") or "").strip(),
                            title=title,
                            url="",
                            score=float(hit.get("score") or 0.9),
                            metadata=meta,
                        )
                    )
                logger.info(
                    "retrieve: injected %d leading session chunks summarize=%s "
                    "latest_only=%s",
                    len(leading),
                    summarize,
                    not need_older,
                )
            except Exception:
                logger.exception("retrieve: list_session_leading_chunks failed")
        else:
            logger.info("retrieve: CSV overview-only path (skip leading row scan)")

    # One OpenAI embed call shared by website KB + uploaded-doc search.
    query_embedding: list[float] | None = None
    # CRITICAL: when the user is asking about an attached file and we already
    # have session chunks, do NOT search the website KB — that caused
    # "explain this invoice" answers mixed with NCGTC website PDFs.
    need_website = not (prefer_uploads and accepted)
    if need_website or not accepted:
        try:
            from ingestion.sqlite_kb import embed_query

            query_embedding = embed_query(cleaned)
        except Exception:
            logger.exception(
                "retrieve: shared query embed failed; stores will embed themselves"
            )

    if vectorstore is not None:
        try:
            pairs = vectorstore.similarity_search_with_relevance_scores(
                cleaned, k=search_k
            )
            for doc, raw_score in pairs:
                meta = dict(doc.metadata or {})
                meta.setdefault("scope", "global")
                accepted.append(
                    RetrievedChunk(
                        content=(doc.page_content or "").strip(),
                        title=str(meta.get("title") or "").strip(),
                        url=str(meta.get("source_url") or meta.get("url") or "").strip(),
                        score=_normalize_score(raw_score),
                        metadata=meta,
                    )
                )
        except Exception:
            logger.exception("retrieve: injected vectorstore failed")
    elif need_website:
        accepted.extend(
            _search_website_kb(cleaned, search_k, query_embedding=query_embedding)
        )
        # Pull live Board/CEO bios that plain "who is ceo" similarity can miss.
        if prefer_current:
            for alt in leadership_expanded_queries(cleaned):
                try:
                    extra = _search_website_kb(
                        alt, max(8, search_k // 2), query_embedding=None
                    )
                    accepted.extend(extra)
                except Exception:
                    logger.exception("retrieve: expanded leadership query failed: %r", alt)
        elif historical and hist_year:
            for alt in (
                f"CEO NCGTC {hist_year}",
                f"Chief Executive Officer appointed {hist_year}",
                f"Whole-time Director {hist_year}",
            ):
                try:
                    accepted.extend(
                        _search_website_kb(alt, max(8, k), query_embedding=None)
                    )
                except Exception:
                    logger.exception("retrieve: historical expand failed: %r", alt)

    # Similarity search over uploads — only when the ask is document-related
    # (or a data ask with session uploads). Website NCGTC questions skip this
    # entirely to avoid scanning thousands of upload vectors.
    # When prefer_uploads and we already injected leading/overview chunks, skip
    # extra ANN (and website already skipped via need_website=False).
    should_search_uploads = include_uploaded and not (prefer_uploads and accepted)
    if should_search_uploads and not prefer_uploads:
        # Clear NCGTC website topics: skip upload ANN unless user has an explicit data ask.
        if _NCGTC_TOPIC_RE.search(cleaned) and not _DATA_ASK_RE.search(cleaned):
            should_search_uploads = False
        else:
            try:
                from documents.vectorstore import session_has_uploads as _session_has_uploads

                has_sess = bool(session_id) and _session_has_uploads(session_id)
            except Exception:
                has_sess = False
            if not has_sess and not _DATA_ASK_RE.search(cleaned):
                # No session uploads and not a data ask — website KB is enough.
                should_search_uploads = False

    if should_search_uploads:
        try:
            from documents.vectorstore import search_uploaded_combined

            upload_k = k * 2 if prefer_uploads else k
            upload_floor = 0.0 if prefer_uploads else UPLOAD_RETRIEVE_SCORE_THRESHOLD
            uploaded_hits = search_uploaded_combined(
                cleaned,
                top_k=upload_k,
                score_threshold=upload_floor,
                session_id=session_id,
                query_embedding=query_embedding,
            )
        except Exception:
            logger.exception(
                "retrieve: uploaded-docs search failed; continuing with website KB only"
            )
            uploaded_hits = []

        for hit in uploaded_hits:
            meta = dict(hit.get("metadata") or {})
            title = str(
                meta.get("filename") or meta.get("title") or "Uploaded document"
            ).strip()
            accepted.append(
                RetrievedChunk(
                    content=(hit.get("content") or "").strip(),
                    title=title,
                    url="",
                    score=float(hit.get("score") or 0.0),
                    metadata=meta,
                )
            )

    # Document-referential: put THIS session's uploads first; boost filename matches.
    # Current-fact: prefer org directory pages + newer content dates over old AGMs.
    # Historical: prefer chunks matching the year the user asked about.
    sid = (session_id or "").strip()

    def _rank_key(c: RetrievedChunk):
        meta = c.metadata or {}
        is_upload = _is_upload_chunk(c)
        is_session = (
            str(meta.get("scope") or "").lower() == "session"
            and str(meta.get("session_id") or "").strip() == sid
        )
        bonus = _filename_overlap_bonus(cleaned, meta)
        kind = str(meta.get("chunk_kind") or "")
        overview_rank = 0 if kind in {"csv_overview", "overview"} else 1
        effective = c.score + bonus
        if prefer_uploads:
            # 0 = current session upload, 1 = other upload, 2 = website
            bucket = 0 if is_session else (1 if is_upload else 2)
            return (bucket, overview_rank, -effective)
        if prefer_current:
            return recency_sort_key(
                score=effective,
                content=c.content,
                title=c.title,
                url=c.url,
                metadata=meta,
                prefer_current=True,
                role_boost=ceo_role_boost(cleaned, c.content, c.title),
            )
        if historical:
            return historical_year_sort_key(
                score=effective,
                content=c.content,
                title=c.title,
                metadata=meta,
                year=hist_year,
            )
        return (0, overview_rank, -effective)

    accepted.sort(key=_rank_key)

    deduped: list[RetrievedChunk] = []
    seen: set[tuple[str, str]] = set()
    for chunk in accepted:
        dedup_key = (chunk.title, chunk.content[:200])
        if dedup_key in seen:
            continue
        seen.add(dedup_key)
        deduped.append(chunk)

    if prefer_current:
        before = len(deduped)
        deduped = filter_stale_leadership_chunks(deduped)
        if len(deduped) != before:
            logger.info(
                "retrieve: filtered stale leadership chunks %d -> %d",
                before,
                len(deduped),
            )
        # Ensure high role-boost CEO bios stay in the returned window even when
        # cosine scores are modest compared to generic org pages.
        strong = [
            c
            for c in deduped
            if ceo_role_boost(cleaned, c.content, c.title) >= 0.2
        ]
        if strong:
            rest = [c for c in deduped if c not in strong]
            # strong already recency-sorted within deduped order
            deduped = strong + rest

    # Keep more chunks for document explain/summarize so the model has enough
    # overview text for "10 lines / 10 points" style asks.
    out_k = max(k, 6) if (prefer_uploads and summarize) else k
    if prefer_current:
        out_k = max(out_k, 6)
    if prefer_current or historical:
        # Keep a slightly larger pool so the gate sees fresher alternatives.
        deduped = deduped[: max(out_k * 3, k * 4, 16)]
    else:
        deduped = deduped[: max(out_k * 2, k * 3, k)]

    # For document-scoped asks, focus on ONE best session upload so a vague
    # "EXPLAIN" / "details of this" after attaching a CSV does not mix older files
    # or website PDFs into the answer.
    if prefer_uploads and sid:
        # Never mix website KB into a document-referential answer.
        session_only = [
            c
            for c in deduped
            if _is_upload_chunk(c)
            and str((c.metadata or {}).get("scope") or "").lower() == "session"
            and str((c.metadata or {}).get("session_id") or "").strip() == sid
        ]
        if session_only:
            deduped = session_only
        session_chunks = list(deduped)
        if session_chunks:
            best_doc_id = select_focus_doc_id(session_chunks, cleaned)
            if best_doc_id:
                focused = [
                    c
                    for c in session_chunks
                    if _chunk_doc_key(c) == best_doc_id
                ]
                if focused:
                    deduped = focused
                    logger.info(
                        "retrieve: focused summarize on doc_id=%s filename=%s "
                        "chunks=%d previous=%s",
                        best_doc_id[:36],
                        (focused[0].metadata or {}).get("filename"),
                        len(focused),
                        wants_previous_document(cleaned),
                    )

    contributing_scopes = sorted(
        {str((c.metadata or {}).get("scope") or "global") for c in deduped}
    )
    logger.info(
        "retrieve: query=%r candidates=%d prefer_uploads=%s prefer_current=%s "
        "historical=%s hist_year=%s scopes=%s session_id=%s top_scores=%s "
        "top_titles=%s",
        cleaned[:120],
        len(deduped),
        prefer_uploads,
        prefer_current,
        historical,
        hist_year,
        contributing_scopes,
        (session_id or "")[:36],
        [round(c.score, 4) for c in deduped[:8]],
        [c.title[:40] for c in deduped[:5]],
    )

    if apply_gate:
        passed, gated = apply_grounding_gate(
            deduped,
            score_threshold=score_threshold,
            prefer_uploads=prefer_uploads,
            prefer_current=prefer_current,
            session_id=session_id,
        )
        if not passed:
            return []
        return gated[:out_k]

    return deduped[:out_k]
