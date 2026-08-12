"""
LangGraph orchestration for the NCGTC chat flow.

LangGraph owns branching/state. LangChain components are used only inside nodes
(embeddings/Chroma/splitters live elsewhere). FastAPI streams the graph output.
"""

from __future__ import annotations

import logging
from typing import Any, Literal, TypedDict

from langgraph.graph import END, StateGraph

from config import CHAT_MODEL, OFFICIAL_CONTACT_URL, OFFICIAL_SITE_URL, RETRIEVE_SCORE_THRESHOLD
from rag.intent import classify_intent, quick_precheck
from rag.message_builder import build_messages
from rag.retriever import apply_grounding_gate, retrieve
from rag.types import Intent, RetrievedChunk

logger = logging.getLogger("ncgtc.rag.graph")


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


def _chunk_to_source(
    chunk: RetrievedChunk,
    *,
    session_id: str | None = None,
) -> dict[str, str]:
    title = (chunk.title or "").strip() or "NCGTC website"
    url = (chunk.url or "").strip()
    meta = chunk.metadata or {}
    doc_id = str(meta.get("doc_id") or "").strip()
    source: dict[str, str] = {"title": title, "url": url}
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


def intent_classifier(state: GraphState) -> GraphState:
    query = state.get("query") or ""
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
    # apply_gate=False — grounding_gate node owns the threshold decision.
    chunks = retrieve(
        query,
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
    return {**state, "chunks": chunks, "intent": intent}


def grounding_gate(state: GraphState) -> GraphState:
    from rag.recency import is_current_fact_query
    from rag.retriever import is_document_referential, normalize_user_query

    query = normalize_user_query(state.get("query") or "")
    chunks = list(state.get("chunks") or [])
    prefer_uploads = is_document_referential(
        state.get("query") or "", session_id=state.get("session_id")
    )
    prefer_current = is_current_fact_query(query) and not prefer_uploads
    passed, accepted = apply_grounding_gate(
        chunks,
        score_threshold=RETRIEVE_SCORE_THRESHOLD,
        prefer_uploads=prefer_uploads,
        prefer_current=prefer_current,
        session_id=state.get("session_id"),
    )
    if not passed:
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
        if src["title"] in seen:
            continue
        seen.add(src["title"])
        sources.append(src)

    logger.info(
        "graph.grounding_gate: PASS accepted=%d prefer_uploads=%s prefer_current=%s sources=%s",
        len(accepted),
        prefer_uploads,
        prefer_current,
        [s["title"] for s in sources],
    )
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
    """Fixed 'not published' path — no LLM call for facts."""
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


def _route_after_intent(state: GraphState) -> Literal["generation", "scoped_retrieval"]:
    intent = state.get("intent")
    if intent in {"conversational", "sensitive"}:
        return "generation"
    return "scoped_retrieval"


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
        },
    )
    graph.add_edge("scoped_retrieval", "grounding_gate")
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
