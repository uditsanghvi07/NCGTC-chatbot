"""Public chat history read + profile save — messages only, no IP/location leak."""

from __future__ import annotations

import asyncio
import logging

from fastapi import APIRouter, HTTPException, Request

from backend.auth import resolve_user_id
from backend.db import (
    ensure_session,
    get_session,
    list_session_messages,
    update_session_display_name,
    update_session_location,
)
from backend.geo import resolve_location
from backend.rate_limit import client_ip
from backend.schemas import SessionProfileRequest

logger = logging.getLogger("ncgtc.backend.chat_routes")

router = APIRouter(prefix="/chat", tags=["chat"])


async def _resolve_location_in_background(session_id: str, ip: str) -> None:
    try:
        location = await asyncio.to_thread(resolve_location, ip)
        update_session_location(session_id, location)
    except Exception:
        logger.exception("Background location resolve failed for session=%s", session_id)


@router.post("/profile")
async def save_chat_profile(request: Request, body: SessionProfileRequest) -> dict:
    """
    Persist the sidebar display name for a session (creates the session row if needed).
    IP/location are stored server-side only — never returned to the widget.
    """
    session_id = body.session_id.strip()
    if not session_id:
        raise HTTPException(status_code=422, detail="session_id is required")

    display_name = (body.display_name or "").strip() or None
    user_id = resolve_user_id(request)
    ip = client_ip(request)
    user_agent = request.headers.get("User-Agent", "") or ""

    existing = get_session(session_id)
    if existing is None:
        ensure_session(
            session_id=session_id,
            user_id=user_id,
            ip_address=ip,
            location="resolving",
            user_agent=user_agent,
            display_name=display_name,
        )
        asyncio.create_task(_resolve_location_in_background(session_id, ip))
    else:
        update_session_display_name(session_id, display_name)
        # Re-resolve if still placeholder / unknown from an earlier local lookup.
        loc = (existing.get("location") or "").strip().lower()
        if loc in {"", "resolving", "unknown", "local/unknown"}:
            asyncio.create_task(_resolve_location_in_background(session_id, ip))

    logger.info(
        "profile saved session=%s display_name=%s",
        session_id[:36],
        display_name,
    )
    return {"ok": True, "session_id": session_id, "display_name": display_name or ""}


@router.get("/sessions/{session_id}")
def get_chat_session(session_id: str) -> dict:
    """
    Rehydrate a session's message thread for the sidebar (capability-based via
    the session_id UUID). Deliberately excludes ip_address/location/user_agent —
    those stay admin-only per the privacy requirement.
    """
    session = get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    messages = list_session_messages(session_id)
    return {
        "session_id": session_id,
        "messages": [
            {
                "id": m["id"],
                "role": m["role"],
                "content": m["content"],
                "created_at": m["created_at"],
            }
            for m in messages
        ],
    }
