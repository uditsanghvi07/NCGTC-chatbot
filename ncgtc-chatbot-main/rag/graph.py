"""
LangGraph orchestration for the NCGTC chat flow.

LangGraph owns branching/state. LangChain components are used only inside nodes
(embeddings/Chroma/splitters live elsewhere). FastAPI streams the graph output.
"""

from __future__ import annotations

import logging
import re
from typing import Any, Literal, TypedDict

from langgraph.graph import END, StateGraph

from config import CHAT_MODEL, OFFICIAL_CONTACT_URL, OFFICIAL_SITE_URL, RETRIEVE_SCORE_THRESHOLD
from rag.citations import (
    is_document_enumeration_query,
    is_gallery_query,
    is_list_of_schemes_query,
    is_mli_eligibility_query,
    is_mli_list_query,
    is_personal_investment_query,
    is_policy_catalogue_query,
    is_section_page_query,
    query_scheme_codes,
    select_citation_sources,
)
from rag.intent import classify_intent, quick_precheck
from rag.message_builder import build_messages
from rag.retriever import apply_grounding_gate, retrieve
from rag.urls import canonical_public_url, citation_title
from rag.types import Intent, RetrievedChunk

logger = logging.getLogger("ncgtc.rag.graph")

_SCHEME_FOLLOWUP_RE = re.compile(
    r"(?is)\b("
    r"the\s+scheme|this\s+scheme|that\s+scheme|"
    r"this\s+product|that\s+product|the\s+same\s+(scheme|product)|"
    r"this\s+one|salient\s+objective"
    r")\b"
)

MLI_UNAVAILABLE_TEXT = (
    "A published list of registered MLIs for this scheme is not currently available "
    "in the official NCGTC material I have. I cannot name banks or institutions or "
    f"construct a document link. Please check {OFFICIAL_SITE_URL} or the scheme's "
    f"product page, or contact NCGTC via {OFFICIAL_CONTACT_URL}."
)

ENUMERATION_NO_SCHEME_TEXT = (
    "Which product's documents should I list? Please name the scheme "
    "(for example CGFMU, ECLGS 5.0, or GSCD) so I can return the complete indexed set."
)

MLI_NO_SCHEME_TEXT = (
    "Which scheme's registered MLI list do you need? Please name one product "
    "(for example CGFMU, ECLGS 5.0, or GSCD) so I do not mix lists."
)

GALLERY_UNAVAILABLE_TEXT = (
    "A photo gallery page is not in the published material I currently have indexed. "
    f"Please check the official NCGTC website at {OFFICIAL_SITE_URL} "
    f"or contact NCGTC via {OFFICIAL_CONTACT_URL}. "
    "Would you like help with a scheme, an MLI list, or a policy instead?"
)


class GraphState(TypedDict, total=False):
    session_id: str
    history: list[dict[str, str]]
    query: str
    chunks: list[RetrievedChunk]
    grounding_passed: bool
    intent: Intent
    sources: list[dict[str, str]]
    openai_messages: list[dict[str, str]]
    fallback_text: str
    route: str
    retrieval_query: str


def _chunk_to_source(
    chunk: RetrievedChunk,
    *,
    session_id: str | None = None,
) -> dict[str, str]:
    url = canonical_public_url((chunk.url or "").strip())
    title = (
        citation_title((chunk.title or "").strip(), url)
        or (chunk.title or "").strip()
        or "NCGTC website"
    )
    meta = chunk.metadata or {}
    doc_id = str(meta.get("doc_id") or "").strip()
    source_type = str(meta.get("source_type") or "").strip()
    source: dict[str, str] = {"title": title, "url": url}
    if source_type:
        source["source_type"] = source_type
    # Uploaded docs: build a same-origin file URL the widget can open in a new tab.
    if doc_id:
        source["doc_id"] = doc_id
        filename = str(meta.get("filename") or title).strip()
        if filename:
            source["filename"] = filename
        # Relative path works via Vite proxy (/chat → API). Include session_id
        # so session-scoped uploads pass the ownership check.
        sid = (session_id or str(meta.get("session_id") or "")).strip()
        qs = f"?session_id={sid}" if sid else ""
        source["url"] = f"/chat/documents/{doc_id}/file{qs}"
    return source


def chunk_to_source(
    chunk: RetrievedChunk, *, session_id: str | None = None
) -> dict[str, str]:
    return _chunk_to_source(chunk, session_id=session_id)


def intent_classifier(state: GraphState) -> GraphState:
    query = state.get("query") or ""
    if is_personal_investment_query(query):
        logger.info("graph.intent_classifier: personal investment -> outside_domain")
        return {
            **state,
            "intent": "no_match",
            "chunks": [],
            "grounding_passed": False,
            "sources": [],
            "route": "outside_domain",
        }
    pre = quick_precheck(query)
    if pre is not None:
        logger.info("graph.intent_classifier: quick_precheck -> %s", pre)
        return {
            **state,
            "intent": pre,
            "chunks": [],
            "grounding_passed": False,
            "route": "generation" if pre in {"conversational", "sensitive"} else "scoped_retrieval",
        }
    return {**state, "route": "scoped_retrieval"}


def scoped_retrieval(state: GraphState) -> GraphState:
    query = state.get("query") or ""
    session_id = state.get("session_id")
    history = state.get("history") or []

    from rag.retriever import normalize_user_query

    cleaned = normalize_user_query(query)
    retrieval_query = query
    from rag.citations import alias_kind, query_kind as _query_kind

    def _last_scheme_turn() -> str:
        for item in reversed(history):
            if (item.get("role") or "") != "user":
                continue
            text = str(item.get("content") or "").strip()
            if query_scheme_codes(text):
                return text
        return ""

    standalone = bool(
        query_scheme_codes(cleaned)
        or alias_kind(cleaned)
        or is_list_of_schemes_query(cleaned)
        or is_mli_eligibility_query(cleaned)
        or _query_kind(cleaned) in {"policies", "careers", "contact", "organization"}
        or re.search(r"(?i)\bcgtmse\b", cleaned)
    )
    needs_scheme_context = bool(
        (
            _SCHEME_FOLLOWUP_RE.search(cleaned)
            or is_mli_list_query(cleaned)
            or is_document_enumeration_query(cleaned)
            or re.search(r"(?is)^\s*(and\s+)?(it|this|that)\b", cleaned)
        )
        and not query_scheme_codes(cleaned)
    )
    if needs_scheme_context:
        prior = _last_scheme_turn()
        if prior:
            retrieval_query = f"{prior} {query.strip()}"
            logger.info(
                "graph.scoped_retrieval: attached last scheme turn retrieval_query=%r",
                retrieval_query[:180],
            )
    elif len(cleaned.split()) <= 3 and history and not standalone:
        last_user = next(
            (h.get("content", "") for h in reversed(history) if h.get("role") == "user"),
            "",
        )
        if last_user and last_user.strip().lower() != cleaned.lower():
            retrieval_query = f"{last_user.strip()} {query.strip()}"
            logger.info(
                "graph.scoped_retrieval: expanded follow-up retrieval_query=%r",
                retrieval_query[:180],
            )

    retrieval_cleaned = normalize_user_query(retrieval_query)

    if is_gallery_query(retrieval_cleaned):
        logger.info("graph.scoped_retrieval: photo gallery -> official site redirect")
        return {
            **state,
            "chunks": [],
            "grounding_passed": False,
            "intent": "no_match",
            "sources": [{"title": "NCGTC", "url": OFFICIAL_SITE_URL}],
            "route": "fallback",
            "fallback_text": GALLERY_UNAVAILABLE_TEXT,
            "retrieval_query": retrieval_query,
        }

    if is_list_of_schemes_query(retrieval_cleaned):
        from rag.docs_enum import enumerate_schemes_catalogue

        text, sources = enumerate_schemes_catalogue()
        if text:
            logger.info("graph.scoped_retrieval: schemes catalogue names=%d", text.count("\n"))
            return {
                **state,
                "chunks": [],
                "grounding_passed": False,
                "intent": "no_match",
                "sources": sources,
                "route": "fallback",
                "fallback_text": text,
                "retrieval_query": retrieval_query,
            }

    if is_policy_catalogue_query(retrieval_cleaned):
        from rag.docs_enum import enumerate_policies_for_query

        text, sources = enumerate_policies_for_query()
        if text:
            logger.info("graph.scoped_retrieval: policy catalogue sources=%d", len(sources))
            return {
                **state,
                "chunks": [],
                "grounding_passed": False,
                "intent": "no_match",
                "sources": sources,
                "route": "fallback",
                "fallback_text": text,
                "retrieval_query": retrieval_query,
            }

    if is_document_enumeration_query(retrieval_cleaned):
        codes = query_scheme_codes(retrieval_cleaned)
        if not codes:
            logger.info("graph.scoped_retrieval: document enumeration needs a scheme")
            return {
                **state,
                "chunks": [],
                "grounding_passed": False,
                "intent": "no_match",
                "sources": [],
                "route": "fallback",
                "fallback_text": ENUMERATION_NO_SCHEME_TEXT,
            }
        from rag.docs_enum import enumerate_for_query

        text, sources = enumerate_for_query(retrieval_cleaned)
        if text:
            logger.info(
                "graph.scoped_retrieval: document enumeration codes=%s sources=%d",
                codes,
                len(sources),
            )
            return {
                **state,
                "chunks": [],
                "grounding_passed": False,
                "intent": "no_match",
                "sources": sources,
                "route": "fallback",
                "fallback_text": text,
            }
        logger.info("graph.scoped_retrieval: document enumeration empty codes=%s", codes)
        return {
            **state,
            "chunks": [],
            "grounding_passed": False,
            "intent": "no_match",
            "sources": [],
            "route": "fallback",
            "fallback_text": (
                f"No documents for {'/'.join(codes)} are currently indexed from published "
                f"NCGTC material. Please check {OFFICIAL_SITE_URL}."
            ),
        }

    if is_mli_list_query(retrieval_cleaned) and not query_scheme_codes(retrieval_cleaned):
        logger.info("graph.scoped_retrieval: MLI list ask with no scheme — clarify")
        return {
            **state,
            "chunks": [],
            "grounding_passed": False,
            "intent": "no_match",
            "sources": [],
            "route": "fallback",
            "fallback_text": MLI_NO_SCHEME_TEXT,
        }

    if is_mli_list_query(retrieval_cleaned):
        from rag.docs_enum import enumerate_mli_for_query
        from rag.urls import official_product_page

        # Alias expansion turns bare "ECLGS" into "ECLGS 5.0". For MLI lists
        # those are two published PDFs — use the user's wording first.
        mli_query = retrieval_query
        codes = query_scheme_codes(mli_query)
        if not codes:
            mli_query = retrieval_cleaned
            codes = query_scheme_codes(mli_query)
        text, sources = enumerate_mli_for_query(mli_query)
        if text:
            logger.info(
                "graph.scoped_retrieval: MLI catalogue codes=%s sources=%d",
                codes,
                len(sources),
            )
            return {
                **state,
                "chunks": [],
                "grounding_passed": False,
                "intent": "no_match",
                "sources": sources,
                "route": "fallback",
                "fallback_text": text,
                "retrieval_query": retrieval_query,
            }
        product = official_product_page(codes[0]) if codes else OFFICIAL_SITE_URL
        logger.info("graph.scoped_retrieval: MLI hard-gate miss codes=%s", codes)
        return {
            **state,
            "chunks": [],
            "grounding_passed": False,
            "intent": "no_match",
            "sources": [{"title": "NCGTC", "url": product}] if product else [],
            "route": "fallback",
            "fallback_text": (
                f"A published list of registered MLIs for this scheme is not currently "
                f"available in the official NCGTC material I have. I cannot name banks "
                f"or construct a document link. Please check the product page at {product} "
                f"or {OFFICIAL_SITE_URL}, or contact NCGTC via {OFFICIAL_CONTACT_URL}."
            ),
        }

    # apply_gate=False — grounding_gate node owns the threshold decision.
    chunks = retrieve(
        retrieval_query,
        session_id=session_id,
        apply_gate=False,
        score_threshold=0.0,  # keep candidates; gate filters next
    )
    intent = classify_intent(query, chunks, use_llm_fallback=False)

    logger.info(
        "graph.scoped_retrieval: chunks=%d intent=%s session_id=%s",
        len(chunks),
        intent,
        (session_id or "")[:36],
    )
    return {**state, "chunks": chunks, "intent": intent, "retrieval_query": retrieval_query}


def grounding_gate(state: GraphState) -> GraphState:
    from rag.recency import is_current_fact_query
    from rag.retriever import is_document_referential, normalize_user_query

    query = normalize_user_query(state.get("query") or "")
    gate_query = normalize_user_query(state.get("retrieval_query") or query) or query
    chunks = list(state.get("chunks") or [])
    prefer_uploads = is_document_referential(
        state.get("query") or "", session_id=state.get("session_id")
    )
    prefer_current = is_current_fact_query(query) and not prefer_uploads
    prefer_facts = is_section_page_query(query) and not prefer_uploads
    passed, accepted = apply_grounding_gate(
        chunks,
        score_threshold=RETRIEVE_SCORE_THRESHOLD,
        prefer_uploads=prefer_uploads,
        prefer_current=prefer_current,
        prefer_facts=prefer_facts,
        session_id=state.get("session_id"),
        query=gate_query,
    )
    if not passed:
        if is_mli_list_query(gate_query):
            logger.info("graph.grounding_gate: MLI miss after gate")
            return {
                **state,
                "chunks": [],
                "grounding_passed": False,
                "intent": "no_match",
                "route": "fallback",
                "sources": [],
                "fallback_text": MLI_UNAVAILABLE_TEXT,
            }
        logger.info(
            "graph.grounding_gate: FAIL -> fallback prefer_uploads=%s prefer_current=%s",
            prefer_uploads,
            prefer_current,
        )
        return {
            **state,
            "chunks": [],
            "grounding_passed": False,
            "intent": "no_match",
            "route": "fallback",
            "sources": [],
        }

    sources: list[dict[str, str]] = []
    seen: set[str] = set()
    for chunk in accepted:
        src = _chunk_to_source(chunk, session_id=state.get("session_id"))
        key = (src.get("url") or src["title"]).strip()
        if key in seen:
            continue
        seen.add(key)
        sources.append(src)

    logger.info(
        "graph.grounding_gate: PASS accepted=%d prefer_uploads=%s prefer_current=%s sources=%s",
        len(accepted),
        prefer_uploads,
        prefer_current,
        [s["title"] for s in sources],
    )

    if not prefer_uploads:
        sources = select_citation_sources(gate_query, sources)
    else:
        sources = sources[:2]

    if prefer_facts and not prefer_uploads:
        accepted = accepted[:3]

    return {
        **state,
        "chunks": accepted,
        "grounding_passed": True,
        "intent": "grounded",
        "sources": sources,
        "route": "content_router",
    }


def content_router(state: GraphState) -> GraphState:
    chunks = list(state.get("chunks") or [])
    route = "text"
    if chunks:
        top = chunks[0]
        meta = top.metadata or {}
        if meta.get("structured_data") or str(meta.get("source_type") or "") in {
            "structured_data",
            "csv",
        }:
            route = "structured_csv"
    logger.info("graph.content_router: route=%s", route)
    return {**state, "route": route}


def generation(state: GraphState) -> GraphState:
    query = state.get("query") or ""
    intent: Intent = state.get("intent") or "no_match"  # type: ignore[assignment]
    chunks = list(state.get("chunks") or []) if intent == "grounded" else []
    history = list(state.get("history") or [])

    # Structured CSV path still uses grounded prompt with row context for now
    # (full pandas agent can be slotted here later without changing the graph).
    messages = build_messages(query, chunks, intent, history=history)
    sources = list(state.get("sources") or [])
    if intent != "grounded":
        sources = []
    logger.info(
        "graph.generation: intent=%s messages=%d chunks=%d model=%s",
        intent,
        len(messages),
        len(chunks),
        CHAT_MODEL,
    )
    return {**state, "openai_messages": messages, "sources": sources, "fallback_text": ""}


def fallback(state: GraphState) -> GraphState:
    """Fixed reply when we must not invent NCGTC facts — no extra URLs."""
    query = state.get("query") or ""
    preset = (state.get("fallback_text") or "").strip()
    sources = list(state.get("sources") or [])
    if preset:
        logger.info("graph.fallback: using preset text chars=%d sources=%d", len(preset), len(sources))
        return {
            **state,
            "intent": "no_match",
            "chunks": [],
            "sources": sources,
            "grounding_passed": False,
            "openai_messages": [],
            "fallback_text": preset,
        }
    if is_personal_investment_query(query):
        text = (
            "NCGTC does not offer personal investment products. You cannot invest "
            "personal savings in NCGTC the way you would in a mutual fund or company shares. "
            "NCGTC administers credit guarantee schemes for Member Lending Institutions. "
            "For personal investing, please consult a SEBI-registered advisor."
        )
        logger.info("graph.fallback: personal investment outside-domain reply")
    else:
        text = (
            f"I couldn't find specific information about that in the available NCGTC content. "
            f"Please check the official website at {OFFICIAL_SITE_URL} or contact NCGTC via "
            f"{OFFICIAL_CONTACT_URL} for clarification."
        )
        logger.info("graph.fallback: emitting fixed not-found response")
    return {
        **state,
        "intent": "no_match",
        "chunks": [],
        "sources": [],
        "grounding_passed": False,
        "openai_messages": [],
        "fallback_text": text,
    }


def _route_after_intent(state: GraphState) -> Literal["generation", "scoped_retrieval", "fallback"]:
    if state.get("route") == "outside_domain":
        return "fallback"
    intent = state.get("intent")
    if intent in {"conversational", "sensitive"}:
        return "generation"
    return "scoped_retrieval"


def _route_after_retrieval(state: GraphState) -> Literal["fallback", "grounding_gate"]:
    if (state.get("fallback_text") or "").strip():
        return "fallback"
    return "grounding_gate"


def _route_after_gate(state: GraphState) -> Literal["fallback", "content_router"]:
    if state.get("grounding_passed"):
        return "content_router"
    return "fallback"


def build_chat_graph():
    graph = StateGraph(GraphState)
    graph.add_node("intent_classifier", intent_classifier)
    graph.add_node("scoped_retrieval", scoped_retrieval)
    graph.add_node("grounding_gate", grounding_gate)
    graph.add_node("content_router", content_router)
    graph.add_node("generation", generation)
    graph.add_node("fallback", fallback)

    graph.set_entry_point("intent_classifier")
    graph.add_conditional_edges(
        "intent_classifier",
        _route_after_intent,
        {
            "generation": "generation",
            "scoped_retrieval": "scoped_retrieval",
            "fallback": "fallback",
        },
    )
    graph.add_conditional_edges(
        "scoped_retrieval",
        _route_after_retrieval,
        {
            "fallback": "fallback",
            "grounding_gate": "grounding_gate",
        },
    )
    graph.add_conditional_edges(
        "grounding_gate",
        _route_after_gate,
        {
            "fallback": "fallback",
            "content_router": "content_router",
        },
    )
    graph.add_edge("content_router", "generation")
    graph.add_edge("generation", END)
    graph.add_edge("fallback", END)
    return graph.compile()


_GRAPH = None


def get_chat_graph():
    global _GRAPH
    if _GRAPH is None:
        _GRAPH = build_chat_graph()
    return _GRAPH


def run_chat_graph(
    *,
    query: str,
    session_id: str,
    history: list[dict[str, str]] | None = None,
) -> GraphState:
    """Synchronous invoke used by the SSE adapter."""
    graph = get_chat_graph()
    initial: GraphState = {
        "session_id": session_id,
        "history": list(history or []),
        "query": query,
        "chunks": [],
        "grounding_passed": False,
        "sources": [],
    }
    result = graph.invoke(initial)
    return result  # type: ignore[return-value]
