"""Shared SlowAPI limiter (chat + uploads).

CORS preflight (OPTIONS) must never be rate-limited — SlowAPI otherwise returns
400 on OPTIONS /chat/stream and the browser never sends the real POST.

Behind Vite / VS Code port forwarding, request.client is often 127.0.0.1 for
every visitor. Prefer X-Forwarded-For / X-Session-Id so one user cannot burn
the shared loopback rate-limit bucket for everyone.
"""

from __future__ import annotations

from fastapi import Request
from slowapi import Limiter


def client_ip(request: Request) -> str:
    forwarded = request.headers.get("X-Forwarded-For") or request.headers.get("x-forwarded-for")
    if forwarded:
        first = forwarded.split(",")[0].strip()
        if first and first not in {"unknown"}:
            return first
    real_ip = (request.headers.get("X-Real-IP") or request.headers.get("x-real-ip") or "").strip()
    if real_ip:
        return real_ip
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


def client_or_session_key(request: Request) -> str:
    """
    Rate-limit key for public chat uploads.

    Prefer X-Session-Id (widget sends this) so each chat session has its own
    budget when all proxied traffic looks like 127.0.0.1.
    """
    sid = (request.headers.get("X-Session-Id") or request.headers.get("x-session-id") or "").strip()
    if sid:
        return f"session:{sid[:64]}"
    return f"ip:{client_ip(request)}"


def is_preflight(request: Request) -> bool:
    return request.method.upper() == "OPTIONS"


limiter = Limiter(key_func=client_ip)
