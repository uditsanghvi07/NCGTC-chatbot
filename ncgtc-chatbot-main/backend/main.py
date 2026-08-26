"""FastAPI application entrypoint for the NCGTC RAG chatbot backend."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded

from backend.admin_routes import router as admin_router
from backend.auth import resolve_user_id
from backend.chat import iter_sse_chat
from backend.chat_routes import router as chat_router
from backend.db import (
    add_message,
    ensure_session,
    get_session,
    init_db,
    update_session_display_name,
    update_session_location,
)
from backend.geo import resolve_location
from backend.memory import append_turn, get_history
from backend.public_documents_routes import router as public_documents_router
from backend.rate_limit import client_ip, is_preflight, limiter
from backend.schemas import ChatStreamRequest
from config import CORS_ORIGINS, CORS_ORIGIN_REGEX, ALLOW_TUNNEL_CORS, HOST, PORT, RATE_LIMIT_CHAT, UPLOADS_DIR
from documents.cleanup import session_cleanup_loop
from documents.registry import init_documents_table
from documents.routes import router as documents_router
from backend.spa import mount_widget_ui
from ingestion.logging_config import setup_logging
from rag.retriever import warm_up as warm_up_retriever

logger = setup_logging()
logging.getLogger("ncgtc.backend").setLevel(logging.INFO)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    init_documents_table()
    UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
    logger.info(
        "Backend started CORS=%s rate_limit_chat=%s uploads=%s",
        CORS_ORIGINS,
        RATE_LIMIT_CHAT,
        UPLOADS_DIR,
    )
    # Pay the chromadb/langchain import + collection-open cost now, not on the
    # first real user message.
    asyncio.create_task(asyncio.to_thread(warm_up_retriever))
    # Hourly TTL cleanup for session-scoped uploads (global KB never touched).
    asyncio.create_task(session_cleanup_loop())
    yield


app = FastAPI(
    title="NCGTC RAG Chatbot API",
    version="0.5.0",
    description="NCGTC RAG API — chat, document ingestion, admin sessions.",
    lifespan=lifespan,
)
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)
# CORS must be outermost so OPTIONS preflight never hits SlowAPI / route validators.
# Do not add SlowAPIMiddleware — decorator limits + exception handler are enough,
# and the middleware is a known source of OPTIONS 400 on /chat/stream.
app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    # Localhost always; optionally VS Code / GitHub Dev Tunnel hosts for sharing.
    allow_origin_regex=(
        CORS_ORIGIN_REGEX
        if ALLOW_TUNNEL_CORS
        else r"^http://(localhost|127\.0\.0\.1):\d+$"
    ),
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["*"],
    expose_headers=["*"],
)
app.include_router(admin_router)
app.include_router(documents_router)
app.include_router(chat_router)
app.include_router(public_documents_router)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


async def _resolve_location_in_background(session_id: str, ip: str) -> None:
    """
    Geolocation is a network call to a third-party service (ip-api.com) — never
    await it on the chat response path. Runs off-thread and backfills the row.
    """
    try:
        location = await asyncio.to_thread(resolve_location, ip)
        update_session_location(session_id, location)
    except Exception:
        logger.exception("Background location resolve failed for session=%s", session_id)


@app.post("/chat/stream")
@limiter.limit(RATE_LIMIT_CHAT, methods=["POST"], exempt_when=is_preflight)
async def chat_stream(request: Request, body: ChatStreamRequest) -> StreamingResponse:
    """
    Stream a grounded RAG reply as Server-Sent Events.

    SSE event payload types: meta | token | done | error
    IP/location are stored server-side only — never returned to the public widget.
    """
    session_id = body.session_id.strip()
    message = body.message.strip()
    if not session_id or not message:
        raise HTTPException(status_code=422, detail="session_id and message are required")

    user_id = resolve_user_id(request)
    ip = client_ip(request)
    user_agent = request.headers.get("User-Agent", "") or ""

    existing = get_session(session_id)
    if existing is None:
        # Location is resolved after the response starts (see below) — never
        # block the first token on a third-party network call.
        ensure_session(
            session_id=session_id,
            user_id=user_id,
            ip_address=ip,
            location="resolving",
            user_agent=user_agent,
            display_name=body.display_name,
        )
        asyncio.create_task(_resolve_location_in_background(session_id, ip))
    else:
        if body.display_name is not None:
            update_session_display_name(session_id, body.display_name)
        loc = (existing.get("location") or "").strip().lower()
        if loc in {"", "resolving", "unknown", "local/unknown"}:
            asyncio.create_task(_resolve_location_in_background(session_id, ip))
        logger.info(
            "session resume id=%s user_id=%s (guest=%s)",
            session_id,
            user_id,
            user_id is None,
        )

    add_message(session_id=session_id, role="user", content=message)
    history = get_history(session_id)
    append_turn(session_id, "user", message)

    async def event_source() -> AsyncIterator[str]:
        assistant_text = ""
        try:
            async for sse_chunk, maybe_full in iter_sse_chat(
                message=message,
                history=history,
                session_id=session_id,
            ):
                if maybe_full:
                    assistant_text = maybe_full
                yield sse_chunk
        finally:
            if assistant_text.strip():
                add_message(session_id=session_id, role="assistant", content=assistant_text)
                append_turn(session_id, "assistant", assistant_text)
            else:
                logger.warning("No assistant text persisted for session=%s", session_id)

    return StreamingResponse(
        event_source(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


# Last: widget SPA (chat=/  admin=/staff). Must come after every API route.
mount_widget_ui(app)


def run() -> None:
    import uvicorn

    uvicorn.run("backend.main:app", host=HOST, port=PORT, reload=False)


if __name__ == "__main__":
    run()
