"""Retriever with scoped multi-source search + measured grounding gate.

Knowledge base: prefers SQLite KB (in-memory index) when populated.
"""

from __future__ import annotations

import logging
import re
from functools import lru_cache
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
    is_current_scheme_query,
    is_historical_query,
    leadership_expanded_queries,
    recency_sort_key,
    requested_year,
    scheme_recency_sort_key,
)
from rag.citations import (
    is_document_enumeration_query,
    is_official_document_query,
    is_personal_investment_query,
    is_section_page_query,
    is_list_of_schemes_query,
    is_mli_list_query,
    query_kind,
    query_scheme_codes,
    section_needles,
    url_section_score,
)
from rag.urls import canonical_public_url, citation_title, is_official_pdf_url, scheme_code_from_url
from rag.types import RetrievedChunk

logger = logging.getLogger("ncgtc.rag.retriever")


def _chunk_url(meta: dict[str, Any]) -> str:
    return canonical_public_url(
        str(meta.get("source_url") or meta.get("url") or meta.get("source") or "")
    )


def _chunk_title(meta: dict[str, Any], url: str = "") -> str:
    return citation_title(str(meta.get("title") or meta.get("filename") or ""), url)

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
    (re.compile(r"(?i)\bpolices\b"), "policies"),
    (re.compile(r"(?i)\bproduts\b"), "products"),
    (re.compile(r"(?i)\bproucts\b"), "products"),
    (re.compile(r"(?i)\bdiffernt\b"), "different"),
    (re.compile(r"(?i)\bdiferent\b"), "different"),
    (re.compile(r"(?i)\bfinf\b"), "find"),
    (re.compile(r"(?i)\bcurent\b"), "current"),
    (re.compile(r"(?i)\bschmes\b"), "schemes"),
    (re.compile(r"(?i)\bschme\b"), "scheme"),
    (re.compile(r"(?i)\bpolicys\b"), "policies"),
    (re.compile(r"(?i)\bdocuemnt\b"), "document"),
    (re.compile(r"(?i)\bdocumetn\b"), "document"),
    (re.compile(r"(?i)\battched\b"), "attached"),
    (re.compile(r"(?i)\batached\b"), "attached"),
    (re.compile(r"(?i)\buplod(ed)?\b"), "uploaded"),
    # "dis/dese/this" as this — Hindi-English typing
    (re.compile(r"(?i)\bdis\b"), "this"),
    (re.compile(r"(?i)\bdese\b"), "this"),
    (re.compile(r"(?i)\bths\b"), "this"),
    (re.compile(r"(?i)\bmu\s+scheme\b"), "CGFMU scheme"),
    (re.compile(r"(?i)\bunder\s+mu\s+scheme\b"), "under CGFMU scheme"),
    (re.compile(r"(?i)\bguarntee\b"), "guarantee"),
    (re.compile(r"(?i)\blockin\b"), "lock-in"),
    (re.compile(r"(?i)\beclgs\s*5\b"), "ECLGS 5.0"),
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


@lru_cache(maxsize=512)
def normalize_user_query(query: str) -> str:
    """Fix typos/shorthand and expand short role follow-ups for retrieval.

    PERF: this is called several times per retrieve() (directly, and again
    inside is_document_referential / is_summarize_request / wants_previous_document
    / wants_latest_document on the same already-normalized string). The function
    is pure and idempotent, so it's safe to cache — avoids re-running ~50 regex
    substitutions 4-5x per single user turn.
    """
    q = (query or "").strip()
    if not q:
        return ""
    for pattern, repl in _TYPO_FIXES:
        q = pattern.sub(repl, q)
    q = re.sub(r"\s+", " ", q).strip()
    try:
        from rag.aliases import expand_known_aliases

        q = expand_known_aliases(q)
    except Exception:
        pass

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
    # FIX (was a false-positive source): the trailing doc-noun group used to be
    # optional here, so a bare "please explain" / "explain" / "summarize" /
    # "describe" with NO file/document mentioned at all would match this whole
    # alternative and force is_document_referential() -> True even for pure
    # NCGTC website questions like "explain the eligibility criteria for ECLGS".
    # That could make apply_grounding_gate() drop correct website chunks in
    # favor of an unrelated global admin-uploaded document. The noun is now
    # mandatory — bare explain/summarize/describe (no uploads in session) is
    # instead handled safely further down in is_document_referential(), gated
    # behind an actual has_uploads check.
    r"(please\s+)?(explain|summarize|describe)\s*"
    r"(the\s+|this\s+|that\s+|attached\s+|uploaded\s+|new\s+)?"
    r"(file|document|pdf|docx|csv)|"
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

    has_session = False
    if session_id:
        try:
            from documents.vectorstore import session_has_uploads

            has_session = session_has_uploads(session_id)
        except Exception:
            has_session = False

    has_global = False
    try:
        from documents.vectorstore import has_global_uploads

        has_global = has_global_uploads()
    except Exception:
        has_global = False

    if not has_session and not has_global:
        return False

    # Official NCGTC website topics stay on the KB. Do not let "how many"
    # (also used for CSV row counts) pull scheme questions into admin PDFs.
    if _NCGTC_TOPIC_RE.search(q) and not re.search(
        r"(?i)\binvoice\b|\b[\w.-]+\.(pdf|docx?|csv|txt|xlsx?)\b",
        q,
    ):
        return False
    if _SUMMARIZE_RE.search(q) or _DATA_ASK_RE.search(q):
        return True
    if re.search(r"(?i)\binvoice\b|#\s*\d{4,}|\b\d{6,}\b", q):
        return True
    if re.search(r"(?i)\b[\w.-]+\.(pdf|docx?|csv|txt|xlsx?)\b", q):
        return True
    if has_session:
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
    """Boost chunks whose filename/URL tokens appear in the user query."""
    meta = metadata or {}
    blob = " ".join(
        [
            str(meta.get("filename") or ""),
            str(meta.get("title") or ""),
            str(meta.get("source_url") or meta.get("url") or ""),
        ]
    ).lower()
    blob = blob.replace("_", " ").replace("-", " ").replace("/", " ")
    if not blob.strip():
        return 0.0
    q_tokens = {
        t
        for t in re.findall(r"[a-z0-9]+", (query or "").lower())
        if len(t) > 2
        and t
        not in {
            "the",
            "this",
            "that",
            "file",
            "document",
            "data",
            "what",
            "how",
            "pdf",
            "link",
            "url",
            "official",
            "website",
            "ncgtc",
        }
    }
    if not q_tokens:
        return 0.0
    hits = sum(1 for t in q_tokens if t in blob)
    return min(0.22, 0.05 * hits)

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
    """True for chat/admin file embeddings, not NCGTC website pages/PDFs."""
    meta = chunk.metadata or {}
    if (chunk.url or "").startswith("http") or str(meta.get("source_url") or "").startswith("http"):
        return False
    if meta.get("doc_id") or meta.get("uploaded_at"):
        return True
    scope = str(meta.get("scope") or "").lower()
    return scope == "session"


def _is_official_pdf_chunk(chunk: RetrievedChunk) -> bool:
    meta = chunk.metadata or {}
    kind = str(meta.get("source_type") or "").lower()
    if kind in {"linked_pdf", "pdf"}:
        return True
    return is_official_pdf_url(chunk.url or str(meta.get("source_url") or ""))


def _is_pdf_stub(chunk: RetrievedChunk) -> bool:
    text = (chunk.content or "").strip().lower()
    if "open the url to read the full" in text:
        return True
    return "official ncgtc pdf." in text and len(text) < 500


def _pdf_doc_key(url: str) -> str:
    name = (url or "").rsplit("/", 1)[-1].lower()
    name = re.sub(r"_[0-9a-f]{8,}(?=\.pdf$)", "", name)
    name = re.sub(r"\.pdf$", "", name)
    name = re.sub(r"[^a-z0-9]+", "", name)
    return name


def _prefer_extracted_pdfs(chunks: list[RetrievedChunk]) -> list[RetrievedChunk]:
    """Keep the text-extracted copy of a PDF when a title-only stub also matched."""
    best: dict[str, RetrievedChunk] = {}
    for chunk in chunks:
        if not _is_official_pdf_chunk(chunk):
            continue
        key = _pdf_doc_key(chunk.url or "")
        if not key:
            continue
        prev = best.get(key)
        if prev is None:
            best[key] = chunk
            continue
        if _is_pdf_stub(prev) and not _is_pdf_stub(chunk):
            best[key] = chunk
    chosen: list[RetrievedChunk] = []
    emitted: set[str] = set()
    for chunk in chunks:
        if not _is_official_pdf_chunk(chunk):
            chosen.append(chunk)
            continue
        key = _pdf_doc_key(chunk.url or "")
        if not key:
            chosen.append(chunk)
            continue
        if key in emitted:
            continue
        chosen.append(best.get(key, chunk))
        emitted.add(key)
    return chosen


_PRODUCT_DETAILS_RE = re.compile(r"/product-details/([A-Za-z0-9]+)/", re.I)
_SCHEME_COMPARE_RE = re.compile(
    r"(?is)\b(vs|versus|compar(?:e|ison)|difference|differ|between)\b"
)


def _chunk_source_url(chunk: RetrievedChunk) -> str:
    meta = chunk.metadata or {}
    return str(meta.get("source_url") or chunk.url or "").strip()


def _chunk_scheme_code(chunk: RetrievedChunk) -> str:
    meta = chunk.metadata or {}
    code = str(meta.get("scheme_code") or "").strip().upper()
    if code:
        return code
    return scheme_code_from_url(
        _chunk_source_url(chunk),
        parent_url=str(meta.get("parent_url") or ""),
    )


_SCHEME_CODE_ALIASES = {
    "CRGFTLIH": "CRGFSLIH",
    "CRGFSLIH": "CRGFSLIH",
    "CGSMFI": "MFI",
    "MFI": "MFI",
    "CGSSI": "CGFSI",
    "CGFSI": "CGFSI",
    "CGSEL": "CGFEL",
    "CGFEL": "CGFEL",
}


def _canon_scheme_code(code: str) -> str:
    c = (code or "").strip().upper()
    return _SCHEME_CODE_ALIASES.get(c, c)


def _scheme_codes_match(wanted: str, got: str) -> bool:
    a = _canon_scheme_code(wanted)
    b = _canon_scheme_code(got)
    return bool(a and b and a == b)


def _mli_signal_blob(chunk: RetrievedChunk) -> str:
    meta = chunk.metadata or {}
    return " ".join(
        [
            str(meta.get("filename") or ""),
            str(meta.get("source_url") or chunk.url or ""),
            str(meta.get("title") or chunk.title or ""),
        ]
    ).lower()


def _is_mli_list_chunk(chunk: RetrievedChunk) -> bool:
    """MLI-list signal from filename / URL / title only — never generic scheme prose."""
    blob = _mli_signal_blob(chunk)
    if re.search(r"letter to mli|undertaking|registration format", blob):
        return False
    return bool(
        re.search(
            r"(registered\s+(mlis?|institutions?)|mli\s+list|list_of_registered_mlis|"
            r"list of registered|member\s+lending\s+institution|mli_list)",
            blob,
        )
    )


def _is_generic_mli_list_chunk(chunk: RetrievedChunk) -> bool:
    url = (chunk.url or "").lower()
    title = (chunk.title or "").lower()
    if "registered_mli_list_8038a79254" in url:
        return True
    return title.strip() in {"registered mli list", "list of registered mlis"}


def _chunk_belongs_to_scheme(chunk: RetrievedChunk, scheme: str) -> bool:
    scheme_l = (scheme or "").strip().lower()
    if not scheme_l:
        return False
    url = _chunk_source_url(chunk).lower()
    parent = str((chunk.metadata or {}).get("parent_url") or "").lower()
    filename = str((chunk.metadata or {}).get("filename") or "").lower()
    title = (chunk.title or "").lower()
    if f"/product-details/{scheme_l}/" in url or f"/product-details/{scheme_l}/" in parent:
        return True
    if _scheme_codes_match(scheme, _chunk_scheme_code(chunk)):
        return True
    blob = f"{filename} {title} {url}"
    return bool(re.search(rf"\b{re.escape(scheme_l)}\b", blob))


def _is_multi_scheme_compare_query(query: str) -> bool:
    """True when the user explicitly asked to compare two or more schemes."""
    q = query or ""
    if not _SCHEME_COMPARE_RE.search(q):
        return False
    return len(query_scheme_codes(q)) >= 2


def _lock_chunks_to_asked_schemes(
    chunks: list[RetrievedChunk],
    query: str,
) -> list[RetrievedChunk]:
    """Drop other-scheme product chunks once the asked scheme is in the set.

    Do not mix two product-details paths in CONTEXT unless the user compared them.
    """
    if not chunks or _is_multi_scheme_compare_query(query):
        return chunks
    asked = [_canon_scheme_code(c) for c in query_scheme_codes(query)]
    asked = [c for c in asked if c]
    if not asked:
        return chunks
    asked_set = set(asked)

    matching = [
        c for c in chunks if any(_chunk_belongs_to_scheme(c, code) for code in asked)
    ]
    if not matching:
        kept: list[RetrievedChunk] = []
        dropped = 0
        for c in chunks:
            url = _chunk_source_url(c).lower()
            got = _canon_scheme_code(_chunk_scheme_code(c))
            if "/product-details/" in url or (got and got not in asked_set):
                dropped += 1
                continue
            kept.append(c)
        if dropped:
            logger.info(
                "scheme_lock: no asked-scheme hits; dropped %d foreign product chunks asked=%s",
                dropped,
                asked,
            )
        return kept

    kept = []
    dropped = 0
    for c in chunks:
        url = _chunk_source_url(c).lower()
        if "/en/curated/all-schemes-overview" in url and not is_list_of_schemes_query(
            query
        ):
            dropped += 1
            continue
        if any(_chunk_belongs_to_scheme(c, code) for code in asked):
            kept.append(c)
            continue
        got = _canon_scheme_code(_chunk_scheme_code(c))
        product = _PRODUCT_DETAILS_RE.search(_chunk_source_url(c))
        other_product = bool(
            product and _canon_scheme_code(product.group(1)) not in asked_set
        )
        if other_product or (got and got not in asked_set):
            dropped += 1
            continue
        if "/product-details/" in url:
            dropped += 1
            continue
        kept.append(c)
    if dropped:
        logger.info(
            "scheme_lock: dropped %d other-scheme chunks keep=%s remaining=%d",
            dropped,
            asked,
            len(kept),
        )
    return kept if kept else matching


def apply_grounding_gate(
    chunks: list[RetrievedChunk],
    *,
    score_threshold: float = RETRIEVE_SCORE_THRESHOLD,
    margin: float = GROUNDING_SCORE_MARGIN,
    upload_threshold: float = UPLOAD_RETRIEVE_SCORE_THRESHOLD,
    prefer_uploads: bool = False,
    prefer_current: bool = False,
    prefer_facts: bool = False,
    session_id: str | None = None,
    query: str = "",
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
    if prefer_current or prefer_facts:
        if prefer_current and query:
            from rag.recency import ceo_role_boost

            def _eff(c: RetrievedChunk) -> float:
                return c.score + ceo_role_boost(query, c.content, c.title)
        else:

            def _eff(c: RetrievedChunk) -> float:
                return c.score

        best_effective = max(_eff(c) for c in chunks)
        abs_floor = max(score_threshold * 0.7, score_threshold - 0.15, 0.25)
        if best_effective < abs_floor:
            logger.info(
                "grounding_gate: FAIL(current) best_effective=%.4f abs_floor=%.4f "
                "best_raw=%.4f scores=%s",
                best_effective,
                abs_floor,
                best_overall,
                all_scores,
            )
            return False, []
        accepted = [c for c in chunks if _eff(c) >= abs_floor]
        if not accepted:
            accepted = list(chunks)
        # Confirmed on-role bios only — drop COO/old-PDF chunks that matched
        # generic board/management wording on a CEO (etc.) ask.
        if prefer_current and query:
            from rag.recency import ceo_role_boost as _role_boost

            strong = [c for c in accepted if _role_boost(query, c.content, c.title) > 0]
            if strong:
                accepted = strong
        if query:
            accepted = _lock_chunks_to_asked_schemes(accepted, query)
        if not accepted:
            logger.info("grounding_gate: FAIL(current) empty after scheme lock")
            return False, []
        logger.info(
            "grounding_gate: PASS(current) best_effective=%.4f threshold=%.4f "
            "abs_floor=%.4f accepted=%d scores=%s",
            best_effective,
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
    if accepted and query:
        accepted = _lock_chunks_to_asked_schemes(accepted, query)
    if not accepted:
        logger.info("grounding_gate: FAIL empty after scheme lock")
        return False, []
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
            url = _chunk_url(meta)
            title = _chunk_title(meta, url)
            meta["source_url"] = url
            meta["url"] = url
            meta["title"] = title
            out.append(
                RetrievedChunk(
                    content=(hit.get("content") or "").strip(),
                    title=title,
                    url=url,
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
        url = _chunk_url(meta)
        title = _chunk_title(meta, url)
        meta["source_url"] = url
        meta["url"] = url
        meta["title"] = title
        out.append(
            RetrievedChunk(
                content=(doc.page_content or "").strip(),
                title=title,
                url=url,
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

    if is_personal_investment_query(cleaned):
        logger.info("retrieve: skip personal investment query")
        return []

    k = max(1, int(top_k))
    prefer_uploads = is_document_referential(cleaned, session_id=session_id)
    summarize = is_summarize_request(cleaned)
    prefer_current = is_current_fact_query(cleaned) and not prefer_uploads
    prefer_scheme_current = (
        is_current_scheme_query(cleaned) and not prefer_uploads and not prefer_current
    )
    prefer_docs = (
        is_official_document_query(cleaned)
        or is_mli_list_query(cleaned)
        or is_document_enumeration_query(cleaned)
    ) and not prefer_uploads
    prefer_facts = (
        is_section_page_query(cleaned)
        and not prefer_uploads
        and not prefer_docs
    )
    fact_kind = query_kind(cleaned)
    historical = is_historical_query(cleaned)
    hist_year = requested_year(cleaned) if historical else None
    search_k = k
    if prefer_current or prefer_docs or prefer_scheme_current:
        search_k = max(k * 3, 12)
    if prefer_facts:
        search_k = max(k, 6)
    accepted: list[RetrievedChunk] = []
    overview_only = False

    def _append_upload_hits(hits: list[dict[str, Any]], *, default_score: float = 0.9) -> None:
        for hit in hits:
            meta = dict(hit.get("metadata") or {})
            title = str(
                meta.get("filename") or meta.get("title") or "Uploaded document"
            ).strip()
            accepted.append(
                RetrievedChunk(
                    content=(hit.get("content") or "").strip(),
                    title=title,
                    url="",
                    score=float(hit.get("score") or default_score),
                    metadata=meta,
                )
            )

    # Session attach first (privacy). Admin global docs are common to every chat.
    if prefer_uploads and include_uploaded:
        if session_id:
            try:
                from documents.csv_structured import session_csv_overview_hits

                _append_upload_hits(session_csv_overview_hits(session_id), default_score=0.99)
            except Exception:
                logger.exception("retrieve: session_csv_overview_hits failed")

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
                    _append_upload_hits(leading, default_score=0.9)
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

        session_hit = any(
            str((c.metadata or {}).get("scope") or "").lower() == "session" for c in accepted
        )
        if not overview_only and not session_hit:
            try:
                from documents.vectorstore import list_global_leading_chunks

                _append_upload_hits(
                    list_global_leading_chunks(per_doc=8, max_total=max(k * 2, 12)),
                    default_score=0.9,
                )
            except Exception:
                logger.exception("retrieve: list_global_leading_chunks failed")

    # One OpenAI embed call shared by website KB + uploaded-doc search.
    query_embedding: list[float] | None = None
    # CRITICAL: document-referential asks stay on uploads (session and/or
    # admin-global). Searching the website KB first used to fill `accepted`
    # and then skip upload ANN, so admin PDFs never answered new chats.
    need_website = not prefer_uploads
    if need_website or include_uploaded:
        try:
            from ingestion.sqlite_kb import embed_query

            query_embedding = embed_query(cleaned)
        except Exception:
            logger.exception(
                "retrieve: shared query embed failed; stores will embed themselves"
            )

    if need_website and vectorstore is not None:
        try:
            pairs = vectorstore.similarity_search_with_relevance_scores(
                cleaned, k=search_k
            )
            for doc, raw_score in pairs:
                meta = dict(doc.metadata or {})
                meta.setdefault("scope", "global")
                url = _chunk_url(meta)
                title = _chunk_title(meta, url)
                meta["source_url"] = url
                meta["url"] = url
                meta["title"] = title
                accepted.append(
                    RetrievedChunk(
                        content=(doc.page_content or "").strip(),
                        title=title,
                        url=url,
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
        elif prefer_scheme_current:
            extras = [
                "ECLGS 5.0 Operational Guidelines 08 May 2026",
                "Emergency Credit Line Guarantee Scheme ECLGS 5.0 as on 31 March 2026",
            ]
            if "cgss" in cleaned.lower():
                extras.append("Credit Guarantee Scheme for Start-ups CGSS 20 crore")
            if any(t in cleaned.lower() for t in ("cgfsi", "cgssi", "stand up", "stand-up")):
                extras.append("CGFSI CGSSI Stand Up India guarantee coverage slab")
            if "cgfmu" in cleaned.lower() or "mudra" in cleaned.lower():
                extras.append("CGFMU portfolio guarantee payout cap micro units")
            for alt in extras:
                try:
                    extra = _search_website_kb(
                        alt, max(8, search_k // 2), query_embedding=None
                    )
                    accepted.extend(extra)
                except Exception:
                    logger.exception("retrieve: expanded scheme query failed: %r", alt)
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

        if prefer_docs:
            try:
                from ingestion.sqlite_kb import lexical_document_hits

                for hit in lexical_document_hits(cleaned, top_k=6):
                    meta = dict(hit.get("metadata") or {})
                    meta.setdefault("scope", "global")
                    url = _chunk_url(meta)
                    title = _chunk_title(meta, url)
                    meta["source_url"] = url
                    meta["url"] = url
                    meta["title"] = title
                    accepted.append(
                        RetrievedChunk(
                            content=(hit.get("content") or "").strip(),
                            title=title,
                            url=url,
                            score=float(hit.get("score") or 0.0),
                            metadata=meta,
                        )
                    )
            except Exception:
                logger.exception("retrieve: lexical document lookup failed")

            codes = query_scheme_codes(cleaned)
            if codes:
                try:
                    from ingestion.sqlite_kb import hits_for_scheme_docs

                    pinned = 0
                    for hit in hits_for_scheme_docs(codes, top_k=8):
                        meta = dict(hit.get("metadata") or {})
                        meta.setdefault("scope", "global")
                        url = _chunk_url(meta)
                        title = _chunk_title(meta, url)
                        meta["source_url"] = url
                        meta["url"] = url
                        meta["title"] = title
                        accepted.append(
                            RetrievedChunk(
                                content=(hit.get("content") or "").strip(),
                                title=title,
                                url=url,
                                score=max(float(hit.get("score") or 0.0), 0.92),
                                metadata=meta,
                            )
                        )
                        pinned += 1
                    logger.info(
                        "retrieve: pinned %d scheme document(s) codes=%s",
                        pinned,
                        codes,
                    )
                except Exception:
                    logger.exception("retrieve: scheme document pin failed")

            if is_mli_list_query(cleaned) and codes:
                try:
                    from ingestion.sqlite_kb import chunks_for_urls, enumerate_scheme_documents

                    mli_urls: list[str] = []
                    for rec in enumerate_scheme_documents(codes):
                        title = str(rec.get("title") or "")
                        url = str(rec.get("url") or "")
                        probe = RetrievedChunk(
                            content="",
                            title=title,
                            url=url,
                            score=0.95,
                            metadata={
                                "filename": url.rsplit("/", 1)[-1],
                                "title": title,
                                "source_url": url,
                            },
                        )
                        if _is_mli_list_chunk(probe):
                            mli_urls.append(url)
                    extra_mli = 0
                    for hit in chunks_for_urls(mli_urls, top_k=16):
                        meta = dict(hit.get("metadata") or {})
                        meta.setdefault("scope", "global")
                        url = _chunk_url(meta)
                        title = _chunk_title(meta, url)
                        meta["source_url"] = url
                        meta["url"] = url
                        meta["title"] = title
                        accepted.append(
                            RetrievedChunk(
                                content=(hit.get("content") or "").strip(),
                                title=title,
                                url=url,
                                score=0.97,
                                metadata=meta,
                            )
                        )
                        extra_mli += 1
                    logger.info(
                        "retrieve: pinned %d MLI list content chunks urls=%d codes=%s",
                        extra_mli,
                        len(mli_urls),
                        codes,
                    )
                except Exception:
                    logger.exception("retrieve: MLI enumerate pin failed")

        if prefer_facts:
            needles = section_needles(cleaned)
            if needles:
                try:
                    from ingestion.sqlite_kb import hits_for_url_substr

                    pinned = 0
                    pin_needles = needles
                    pin_top_k = 4
                    pin_one = True
                    if is_list_of_schemes_query(cleaned):
                        pin_needles = (
                            "/en/curated/all-schemes-overview",
                            "/en/products",
                        )
                        pin_top_k = 8
                        pin_one = False
                    for hit in hits_for_url_substr(
                        pin_needles, top_k=pin_top_k, one_per_url=pin_one
                    ):
                        meta = dict(hit.get("metadata") or {})
                        meta.setdefault("scope", "global")
                        url = _chunk_url(meta)
                        title = _chunk_title(meta, url)
                        meta["source_url"] = url
                        meta["url"] = url
                        meta["title"] = title
                        accepted.append(
                            RetrievedChunk(
                                content=(hit.get("content") or "").strip(),
                                title=title,
                                url=url,
                                score=max(float(hit.get("score") or 0.0), 0.93),
                                metadata=meta,
                            )
                        )
                        pinned += 1
                    logger.info(
                        "retrieve: pinned %d section page(s) kind=%s needles=%s",
                        pinned,
                        fact_kind,
                        needles,
                    )
                except Exception:
                    logger.exception("retrieve: section page pin failed")

    # Similarity search over uploads — only when the ask is document-related
    # (or a data ask with session uploads). Website NCGTC questions skip this
    # entirely to avoid scanning thousands of upload vectors.
    # Skip extra ANN when leading/overview chunks already cover a summarize ask.
    # Keep ANN for invoice IDs / filenames that may live later in the file.
    needs_upload_ann = bool(
        re.search(
            r"(?i)#\s*\d{4,}|\b\d{6,}\b|\b(transaction|invoice)\s*(id|#|number)"
            r"|\b[\w.-]+\.(pdf|docx?|csv|txt|xlsx?)\b",
            cleaned,
        )
    )
    skip_upload_ann = bool(overview_only) or (
        prefer_uploads and bool(accepted) and not needs_upload_ann
    )
    should_search_uploads = include_uploaded and not skip_upload_ann
    if should_search_uploads and not prefer_uploads:
        # Clear NCGTC website topics: skip upload ANN unless user has an explicit data ask.
        if _NCGTC_TOPIC_RE.search(cleaned) and not _DATA_ASK_RE.search(cleaned):
            if not is_mli_list_query(cleaned):
                should_search_uploads = False
        else:
            try:
                from documents.vectorstore import (
                    has_global_uploads as _has_global_uploads,
                    session_has_uploads as _session_has_uploads,
                )

                has_sess = bool(session_id) and _session_has_uploads(session_id)
                has_glob = _has_global_uploads()
            except Exception:
                has_sess = False
                has_glob = False
            if not has_sess and not has_glob and not _DATA_ASK_RE.search(cleaned):
                # No shared or session uploads and not a data ask — website KB is enough.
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
        if prefer_scheme_current:
            return scheme_recency_sort_key(
                score=effective,
                content=c.content,
                title=c.title,
                url=c.url,
                query=cleaned,
            )
        if historical:
            return historical_year_sort_key(
                score=effective,
                content=c.content,
                title=c.title,
                metadata=meta,
                year=hist_year,
            )
        if prefer_docs:
            is_pdf = _is_official_pdf_chunk(c)
            stub = 1 if _is_pdf_stub(c) else 0
            q_codes = {code.lower() for code in query_scheme_codes(cleaned)}
            chunk_code = _chunk_scheme_code(c).lower()
            same_scheme = 0
            if q_codes:
                same_scheme = 0 if any(_scheme_codes_match(code, chunk_code) for code in q_codes) else 1
            generic_mli = 1 if _is_generic_mli_list_chunk(c) else 0
            mli_rank = 0 if (is_mli_list_query(cleaned) and _is_mli_list_chunk(c)) else 1
            return (same_scheme, generic_mli, mli_rank, 0 if is_pdf else 1, stub, overview_rank, -effective)
        if prefer_facts:
            pdf_rank = 1 if _is_official_pdf_chunk(c) else 0
            section = -url_section_score(fact_kind, c.url or "")
            html_rank = (
                0
                if str(meta.get("source_type") or "") in {"html_page", "curated_page"}
                else 1
            )
            list_boost = 0
            if is_list_of_schemes_query(cleaned):
                url_l = (c.url or "").lower()
                if "/en/curated/all-schemes-overview" in url_l:
                    list_boost = -2
                elif url_l.rstrip("/").endswith("/en/products"):
                    list_boost = -1
                elif "/en/curated/" in url_l:
                    list_boost = 1
            elif re.search(r"(?i)\bcgtmse\b", cleaned):
                url_l = (c.url or "").lower()
                if "cgtmse-not-ncgtc" in url_l:
                    list_boost = -3
                elif "/product-details/" in url_l:
                    list_boost = 2
            elif re.search(r"(?is)\bright\s+to\s+information\b|\brti\b", cleaned):
                url_l = (c.url or "").lower()
                if "right-information" in url_l:
                    list_boost = -3
                elif "isms" in url_l:
                    list_boost = 2
            return (list_boost, pdf_rank, section, html_rank, overview_rank, -effective)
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
    deduped = _prefer_extracted_pdfs(deduped)
    deduped = _lock_chunks_to_asked_schemes(deduped, cleaned)

    if prefer_docs and is_mli_list_query(cleaned):
        q_codes = query_scheme_codes(cleaned)
        mli_only = [c for c in deduped if _is_mli_list_chunk(c)]
        if q_codes:
            mli_only = [
                c
                for c in mli_only
                if any(_chunk_belongs_to_scheme(c, code) for code in q_codes)
            ]
        # Hard gate: generic scheme pages are never an MLI-list source.
        deduped = mli_only
        logger.info(
            "retrieve: MLI hard filter codes=%s kept=%d",
            q_codes,
            len(deduped),
        )

    if prefer_docs and is_document_enumeration_query(cleaned):
        # Enumeration is owned by graph.py (full corpus). Do not return a top-K mix.
        deduped = []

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
    if prefer_current or prefer_docs:
        out_k = max(out_k, 6)
    if is_mli_list_query(cleaned):
        out_k = max(out_k, 12)
    if prefer_facts:
        out_k = 4 if prefer_docs else 3
        if is_list_of_schemes_query(cleaned):
            out_k = 6
        needles = section_needles(cleaned)
        if is_list_of_schemes_query(cleaned):
            overview = [
                c
                for c in deduped
                if "/en/curated/all-schemes-overview" in (c.url or "").lower()
                or (c.url or "").lower().rstrip("/").endswith("/en/products")
            ]
            if overview:
                rest = [c for c in deduped if c not in overview]
                products = [
                    c
                    for c in rest
                    if (c.url or "").lower().rstrip("/").endswith("/en/products")
                ]
                deduped = overview + products
            scheme_needles = []
        elif re.search(r"(?i)\bcgtmse\b", cleaned):
            cgt = [
                c
                for c in deduped
                if "cgtmse-not-ncgtc" in (c.url or "").lower()
            ]
            if cgt:
                rest = [c for c in deduped if c not in cgt]
                deduped = cgt + rest
            deduped = [
                c
                for c in deduped
                if not (c.url or "").lower().endswith(".pdf")
            ]
            scheme_needles = []
        elif re.search(r"(?is)\bright\s+to\s+information\b|\brti\b", cleaned):
            rti = [
                c
                for c in deduped
                if "right-information" in (c.url or "").lower()
            ]
            if rti:
                rest = [c for c in deduped if c not in rti]
                deduped = rti + rest
            scheme_needles = []
        else:
            scheme_needles = [n for n in needles if "/product-details/" in n.lower()]
        if scheme_needles:
            matched = [
                c
                for c in deduped
                if any(n.lower() in (c.url or "").lower() for n in scheme_needles)
            ]
            if matched:
                deduped = matched
        policy_needles = [
            n
            for n in needles
            if any(
                part in n.lower()
                for part in (
                    "isms",
                    "privacy",
                    "information_security",
                    "/pdf/policies",
                )
            )
        ]
        if policy_needles:
            matched = [
                c
                for c in deduped
                if any(n.lower() in (c.url or "").lower() for n in policy_needles)
            ]
            listing = [
                c
                for c in deduped
                if "/en/policies" in (c.url or "").lower()
                or "/en/isms" in (c.url or "").lower()
            ]
            if matched:
                rest = [c for c in listing if c not in matched]
                deduped = matched + rest
        deduped = deduped[:out_k]
    elif prefer_current or historical:
        # Keep a slightly larger pool so the gate sees fresher alternatives.
        deduped = deduped[: max(out_k * 3, k * 4, 16)]
    else:
        deduped = deduped[: max(out_k * 2, k * 3, k)]

    # For document-scoped asks, focus on ONE best upload so a vague
    # "EXPLAIN" after attaching a CSV does not mix older files or website PDFs.
    # Session attaches stay private; otherwise use admin global docs.
    if prefer_uploads:
        session_only = [
            c
            for c in deduped
            if _is_upload_chunk(c)
            and str((c.metadata or {}).get("scope") or "").lower() == "session"
            and sid
            and str((c.metadata or {}).get("session_id") or "").strip() == sid
        ]
        global_uploads = [
            c
            for c in deduped
            if _is_upload_chunk(c)
            and str((c.metadata or {}).get("scope") or "").lower() == "global"
        ]
        if session_only:
            deduped = session_only
        elif global_uploads:
            deduped = global_uploads
        else:
            deduped = [c for c in deduped if _is_upload_chunk(c)]
        if deduped:
            best_doc_id = select_focus_doc_id(deduped, cleaned)
            if best_doc_id:
                focused = [c for c in deduped if _chunk_doc_key(c) == best_doc_id]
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
        "prefer_scheme_current=%s historical=%s hist_year=%s scopes=%s "
        "session_id=%s top_scores=%s top_titles=%s",
        cleaned[:120],
        len(deduped),
        prefer_uploads,
        prefer_current,
        prefer_scheme_current,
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
            prefer_facts=prefer_facts,
            session_id=session_id,
            query=cleaned,
        )
        if not passed:
            return []
        return gated[:out_k]

    return deduped[:out_k]