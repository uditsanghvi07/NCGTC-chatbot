"""Admin panel API: login, sessions, document text preview."""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from backend.admin_auth import issue_admin_token, require_admin, verify_admin_password
from backend.db import get_session, list_session_messages, list_sessions
from config import EXTRACT_PREVIEW_CHARS
from documents.extractors import extract_text
from documents.processor import stored_file_path
from documents.registry import get_document

logger = logging.getLogger("ncgtc.backend.admin_routes")

router = APIRouter(prefix="/admin", tags=["admin"])


class AdminLoginRequest(BaseModel):
    username: str = Field(..., min_length=1, max_length=128)
    password: str = Field(..., min_length=1, max_length=256)


@router.post("/login")
def admin_login(body: AdminLoginRequest) -> dict:
    if not verify_admin_password(body.username, body.password):
        raise HTTPException(status_code=401, detail="Invalid admin credentials")
    token = issue_admin_token(body.username.strip())
    return {"access_token": token, "token_type": "bearer"}


@router.get("/sessions")
def admin_sessions(_admin: dict = Depends(require_admin)) -> dict:
    sessions = []
    for row in list_sessions():
        sessions.append(
            {
                "session_id": row["session_id"],
                "user_id": row["user_id"] or "guest",
                "display_name": (row.get("display_name") or "").strip(),
                "ip_address": row.get("ip_address") or "",
                "location": row.get("location") or "",
                "message_count": int(row.get("message_count") or 0),
                "started_at": row.get("started_at") or "",
                "last_active_at": row.get("last_active_at") or "",
            }
        )
    return {"sessions": sessions}


@router.get("/sessions/{session_id}")
def admin_session_detail(session_id: str, _admin: dict = Depends(require_admin)) -> dict:
    session = get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    messages = list_session_messages(session_id)
    return {
        "session": {
            "session_id": session["session_id"],
            "user_id": session.get("user_id") or "guest",
            "display_name": (session.get("display_name") or "").strip(),
            "ip_address": session.get("ip_address") or "",
            "location": session.get("location") or "",
            "user_agent": session.get("user_agent") or "",
            "started_at": session.get("created_at") or "",
        },
        "messages": messages,
    }


@router.get("/documents/{doc_id}/preview")
def admin_document_preview(doc_id: str, _admin: dict = Depends(require_admin)) -> dict:
    """
    On-demand extracted text preview (first N chars).
    Not returned by the documents list — must be explicitly requested.
    """
    record = get_document(doc_id)
    if not record:
        raise HTTPException(status_code=404, detail="Document not found")

    path = stored_file_path(doc_id, record["filename"])
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Uploaded file missing on disk")

    try:
        text = extract_text(path, record["file_type"])
    except Exception as exc:
        logger.exception("Preview extraction failed for %s", doc_id)
        raise HTTPException(status_code=500, detail=f"Extraction failed: {exc}") from exc

    preview = (text or "")[:EXTRACT_PREVIEW_CHARS]
    return {
        "doc_id": doc_id,
        "filename": record["filename"],
        "preview": preview,
        "truncated": len(text or "") > EXTRACT_PREVIEW_CHARS,
        "preview_chars": len(preview),
    }
