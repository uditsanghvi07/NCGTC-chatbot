"""Chat orchestration: LangGraph RAG flow + OpenAI streaming (no FastAPI route defs here)."""

from __future__ import annotations

import asyncio
import json
import logging
import re
from collections.abc import AsyncIterator
from typing import Any

from openai import AsyncOpenAI

from config import CHAT_MODEL, OPENAI_API_KEY
from rag.graph import run_chat_graph
from rag.urls import append_missing_document_urls

logger = logging.getLogger("ncgtc.backend.chat")

_MD_LINK_RE = re.compile(r"\[([^\]]+)\]\(([^)\s]+)\)?")
_MD_BOLD_RE = re.compile(r"\*\*(.+?)\*\*")
_MD_ITALIC_RE = re.compile(r"(?<!\*)\*(?!\*)(.+?)(?<!\*)\*(?!\*)")
_MD_HEADING_RE = re.compile(r"(?m)^#{1,6}\s+")


def _strip_markdown_links(text: str) -> str:
    """Convert markdown links/bold/italics into plain text for the chat UI."""
    out = _MD_LINK_RE.sub(lambda m: f"{m.group(1).strip()}\n{m.group(2).strip()}", text or "")
    out = _MD_BOLD_RE.sub(r"\1", out)
    out = _MD_ITALIC_RE.sub(r"\1", out)
    out = _MD_HEADING_RE.sub("", out)
    return out

_async_client: AsyncOpenAI | None = None


def _require_api_key() -> str:
    if not OPENAI_API_KEY:
        raise RuntimeError("OPENAI_API_KEY is not configured")
    return OPENAI_API_KEY


def _get_async_client() -> AsyncOpenAI:
    global _async_client
    if _async_client is None:
        _async_client = AsyncOpenAI(api_key=_require_api_key())
    return _async_client


async def stream_chat_completion(
    messages: list[dict[str, str]],
    *,
    max_tokens: int = 320,
) -> AsyncIterator[str]:
    """Yield assistant text deltas from OpenAI chat.completions streaming."""
    client = _get_async_client()
    stream = await client.chat.completions.create(
        model=CHAT_MODEL,
        messages=messages,  # type: ignore[arg-type]
        temperature=0.2,
        max_tokens=max_tokens,
        stream=True,
    )
    async for event in stream:
        try:
            choice = event.choices[0]
            delta = choice.delta.content or ""
        except Exception:
            continue
        if delta:
            yield delta


def sse_pack(payload: dict[str, Any]) -> str:
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"


async def iter_sse_chat(
    *,
    message: str,
    history: list[dict[str, str]],
    session_id: str,
) -> AsyncIterator[tuple[str, str]]:
    """
    Invoke the LangGraph chat flow off the event loop, then stream tokens.

    Running retrieve/embed in a worker thread keeps the server responsive and
    avoids blocking other concurrent chat requests during retrieval.
    """
    try:
        state = await asyncio.to_thread(
            run_chat_graph,
            query=message,
            session_id=session_id,
            history=history,
        )
    except Exception as exc:
        logger.exception("LangGraph chat prepare failed")
        yield sse_pack({"type": "error", "message": f"Failed to prepare answer: {exc}"}), ""
        return

    intent = state.get("intent") or "no_match"
    chunks = list(state.get("chunks") or [])
    sources = list(state.get("sources") or [])
    fallback_text = (state.get("fallback_text") or "").strip()
    messages = list(state.get("openai_messages") or [])

    yield sse_pack(
        {
            "type": "meta",
            "intent": intent,
            "chunk_count": len(chunks),
            "model": CHAT_MODEL,
            "sources": sources,
            "grounding_passed": bool(state.get("grounding_passed")),
        }
    ), ""

    if fallback_text:
        yield sse_pack({"type": "token", "content": fallback_text}), ""
        yield sse_pack(
            {"type": "done", "content": fallback_text, "sources": sources}
        ), fallback_text
        return

    if not messages:
        err = "Graph produced neither messages nor fallback text"
        yield sse_pack({"type": "error", "message": err}), ""
        return

    assembled: list[str] = []
    from rag.citations import is_document_enumeration_query, is_mli_list_query
    from rag.retriever import is_summarize_request, normalize_user_query

    try:
        token_budget = 700 if is_summarize_request(message) else 320
        if is_mli_list_query(message) or is_document_enumeration_query(message):
            token_budget = 1400
        async for token in stream_chat_completion(messages, max_tokens=token_budget):
            assembled.append(token)
            yield sse_pack({"type": "token", "content": token}), ""
    except Exception as exc:
        logger.exception("OpenAI streaming failed")
        yield sse_pack({"type": "error", "message": f"Streaming failed: {exc}"}), "".join(
            assembled
        )
        return

    resolved_sources = sources
    try:
        from rag.citations import resolve_cited_sources
        from rag.graph import chunk_to_source

        raw_text = _strip_markdown_links("".join(assembled))
        candidate_sources: list[dict[str, str]] = []
        seen_urls: set[str] = set()
        for c in chunks:
            src = chunk_to_source(c, session_id=session_id)
            if src["url"] not in seen_urls:
                seen_urls.add(src["url"])
                candidate_sources.append(src)

        resolved_sources = resolve_cited_sources(
            raw_text, candidate_sources, fallback=sources
        )
        if resolved_sources != sources:
            logger.info(
                "chat: citation re-resolved from %s to %s",
                [s.get("title") for s in sources],
                [s.get("title") for s in resolved_sources],
            )
    except Exception:
        logger.exception("chat: resolve_cited_sources failed; using original sources")

    full = append_missing_document_urls(
        _strip_markdown_links("".join(assembled)),
        resolved_sources,
        query=normalize_user_query(message),
        already_selected=True,
    )
    try:
        from rag.output_guard import guard_final_answer

        guarded = guard_final_answer(
            full,
            chunks=chunks,
            sources=resolved_sources,
            query=message,
        )
        if guarded != full:
            logger.info("chat: output guard modified the final answer")
            full = guarded
    except Exception:
        logger.exception("chat: output guard failed; returning unmodified answer")
    yield sse_pack({"type": "done", "content": full, "sources": resolved_sources}), full
