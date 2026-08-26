"""Auth plumbing — stub verify_token until NCGTC provides their token format."""

from __future__ import annotations

import logging
from typing import Any

from fastapi import Request

from config import SESSION_COOKIE_NAME

logger = logging.getLogger("ncgtc.backend.auth")


def verify_token(token: str) -> str | None:
    """
    Validate an auth token and return a stable user_id, or None if invalid/guest.

    STUB: always returns None for now. When NCGTC shares their token format,
    implement decoding/validation here only — callers already use this hook.
    """
    _ = token  # reserved for future validation
    return None


def extract_token(request: Request) -> str | None:
    """Prefer Authorization Bearer header; fall back to session cookie."""
    auth = request.headers.get("Authorization") or request.headers.get("authorization")
    if auth:
        parts = auth.split(None, 1)
        if len(parts) == 2 and parts[0].lower() == "bearer" and parts[1].strip():
            return parts[1].strip()
        if auth.strip():
            return auth.strip()

    cookie_token = request.cookies.get(SESSION_COOKIE_NAME)
    if cookie_token and cookie_token.strip():
        return cookie_token.strip()
    return None


def resolve_user_id(request: Request) -> str | None:
    """Return authenticated user_id, or None for guest sessions."""
    token = extract_token(request)
    if not token:
        logger.info("auth: no token — guest session")
        return None
    user_id = verify_token(token)
    if user_id is None:
        logger.info("auth: token present but verify_token returned None — guest session")
    return user_id


def auth_context(request: Request) -> dict[str, Any]:
    return {"user_id": resolve_user_id(request), "token_present": extract_token(request) is not None}
