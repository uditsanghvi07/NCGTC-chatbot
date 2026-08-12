"""
MVP admin-panel credential gate.

SECURITY NOTE: Single hardcoded username + hashed password from .env.
This must move to proper role-based / SSO auth before the admin panel is
exposed outside a private network. End-user site auth remains separate
(see backend.auth.verify_token).
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import secrets
import time
from typing import Any

import bcrypt
from fastapi import Depends, HTTPException, Request

from config import (
    ADMIN_PASSWORD_HASH,
    ADMIN_SESSION_SECRET,
    ADMIN_TOKEN_TTL_HOURS,
    ADMIN_USERNAME,
)

logger = logging.getLogger("ncgtc.backend.admin_auth")


def _signing_secret() -> bytes:
    secret = ADMIN_SESSION_SECRET or ADMIN_PASSWORD_HASH or "dev-only-insecure"
    return secret.encode("utf-8")


def verify_admin_password(username: str, password: str) -> bool:
    if not ADMIN_PASSWORD_HASH:
        logger.error("ADMIN_PASSWORD_HASH is not set — admin login disabled")
        return False
    if not hmac.compare_digest(username.strip(), ADMIN_USERNAME):
        return False
    try:
        return bcrypt.checkpw(
            password.encode("utf-8"),
            ADMIN_PASSWORD_HASH.encode("utf-8"),
        )
    except Exception:
        logger.exception("Admin password verify failed")
        return False


def issue_admin_token(username: str) -> str:
    exp = int(time.time()) + max(1, ADMIN_TOKEN_TTL_HOURS) * 3600
    nonce = secrets.token_hex(8)
    payload = f"{username}:{exp}:{nonce}"
    sig = hmac.new(_signing_secret(), payload.encode("utf-8"), hashlib.sha256).hexdigest()
    return f"{payload}:{sig}"


def validate_admin_token(token: str) -> str | None:
    try:
        username, exp_s, nonce, sig = token.split(":")
        exp = int(exp_s)
    except Exception:
        return None
    if exp < int(time.time()):
        return None
    payload = f"{username}:{exp_s}:{nonce}"
    expected = hmac.new(_signing_secret(), payload.encode("utf-8"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, sig):
        return None
    if not hmac.compare_digest(username, ADMIN_USERNAME):
        return None
    return username


def extract_admin_token(request: Request) -> str | None:
    auth = request.headers.get("Authorization") or ""
    parts = auth.split(None, 1)
    if len(parts) == 2 and parts[0].lower() == "bearer" and parts[1].strip():
        return parts[1].strip()
    return None


def require_admin(request: Request) -> dict[str, Any]:
    token = extract_admin_token(request)
    if not token:
        raise HTTPException(status_code=401, detail="Admin authentication required")
    username = validate_admin_token(token)
    if not username:
        raise HTTPException(status_code=401, detail="Invalid or expired admin token")
    return {"username": username}


AdminDep = Depends(require_admin)
