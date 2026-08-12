"""Chat orchestration: LangGraph RAG flow + OpenAI streaming (no FastAPI route defs here)."""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import AsyncIterator
from typing import Any

from openai import AsyncOpenAI

from config import CHAT_MODEL, OPENAI_API_KEY
from rag.graph import run_chat_graph

logger = logging.getLogger("ncgtc.backend.chat")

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


async def stream_chat_completion(messages: list[dict[str, str]]) -> AsyncIterator[str]:
    """Yield assistant text deltas from OpenAI chat.completions streaming."""
    client = _get_async_client()
    stream = await client.chat.completions.create(
        model=CHAT_MODEL,
        messages=messages,  # type: ignore[arg-type]
        temperature=0.2,
        max_tokens=700,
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
        yield sse_pack({"type": "done", "content": fallback_text, "sources": []}), fallback_text
        return

    if not messages:
        err = "Graph produced neither messages nor fallback text"
        yield sse_pack({"type": "error", "message": err}), ""
        return

    assembled: list[str] = []
    try:
        async for token in stream_chat_completion(messages):
            assembled.append(token)
            yield sse_pack({"type": "token", "content": token}), ""
    except Exception as exc:
        logger.exception("OpenAI streaming failed")
        yield sse_pack({"type": "error", "message": f"Streaming failed: {exc}"}), "".join(
            assembled
        )
        return

    full = "".join(assembled)
    yield sse_pack({"type": "done", "content": full, "sources": sources}), full
