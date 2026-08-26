"""
Public (end-user) document upload for the single-page chat app.

No admin auth — this lets a chat user attach a document to ask questions about it,
same as Module 4's pipeline underneath (extract -> chunk/embed -> ncgtc_uploaded_docs),
just without the admin gate and with a tighter rate limit. Status/metadata only is
exposed here; full admin management (list-all, delete, preview) stays admin-only.

File viewing: GET /chat/documents/{doc_id}/file opens the original upload in a new
tab (PDF) or downloads it (CSV/DOCX) so the user can view what the bot cited.
"""

from __future__ import annotations

import logging
import mimetypes
import uuid

from fastapi import APIRouter, BackgroundTasks, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse

from backend.rate_limit import client_or_session_key, is_preflight, limiter
from config import ALLOWED_UPLOAD_EXTENSIONS, MAX_UPLOAD_BYTES, RATE_LIMIT_PUBLIC_UPLOAD
from documents.processor import process_document, stored_file_path
from documents.registry import (
    create_document,
    get_document,
    list_documents,
    list_documents_for_session,
)
from documents.upload_shared import file_type_of, safe_filename, save_upload_to_disk

logger = logging.getLogger("ncgtc.backend.public_documents")

router = APIRouter(prefix="/chat/documents", tags=["chat-documents"])

# Prefer inline display in Chrome for these; others force download (Excel/Word).
_INLINE_TYPES = frozenset({"pdf", "txt"})

_MIME_BY_EXT = {
    "pdf": "application/pdf",
    "csv": "text/csv",
    "txt": "text/plain",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    "ppt": "application/vnd.ms-powerpoint",
}


@router.post("/upload")
@limiter.limit(
    RATE_LIMIT_PUBLIC_UPLOAD,
    methods=["POST"],
    exempt_when=is_preflight,
    key_func=client_or_session_key,
)
async def upload_chat_document(
    request: Request,
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    session_id: str = Form(...),
    display_name: str | None = Form(default=None),
) -> dict:
    content_length = request.headers.get("content-length")
    if content_length:
        try:
            if int(content_length) > MAX_UPLOAD_BYTES + 1024 * 64:
                max_mb = MAX_UPLOAD_BYTES / (1024 * 1024)
                raise HTTPException(
                    status_code=413,
                    detail=(
                        f"File too large. Maximum allowed size is {max_mb:.0f}MB. "
                        "Oversized files are not processed."
                    ),
                )
        except ValueError:
            pass

    original = safe_filename(file.filename or "upload.bin")
    file_type = file_type_of(original)
    if f".{file_type}" not in ALLOWED_UPLOAD_EXTENSIONS:
        raise HTTPException(
            status_code=415,
            detail=(
                f"Unsupported file type '.{file_type}'. "
                f"Allowed: {', '.join(sorted(ALLOWED_UPLOAD_EXTENSIONS))}"
            ),
        )

    doc_id = str(uuid.uuid4())
    dest = stored_file_path(doc_id, original)
    size_bytes = await save_upload_to_disk(file, dest)

    uploaded_by = (display_name or "").strip() or f"guest-{session_id[:8]}"
    create_document(
        doc_id=doc_id,
        filename=original,
        file_type=file_type,
        size_bytes=size_bytes,
        uploaded_by=uploaded_by,
        status="processing",
        scope="session",
        session_id=session_id.strip(),
    )

    background_tasks.add_task(process_document, doc_id)
    logger.info(
        "Public upload queued doc_id=%s filename=%s size=%d session=%s uploaded_by=%s",
        doc_id,
        original,
        size_bytes,
        session_id,
        uploaded_by,
    )
    return {"doc_id": doc_id, "status": "processing", "filename": original}


@router.get("/{doc_id}/status")
def chat_document_status(doc_id: str) -> dict:
    """Minimal status only — no admin fields, no listing-all capability."""
    record = get_document(doc_id)
    if not record:
        raise HTTPException(status_code=404, detail="Document not found")
    return {
        "doc_id": record["doc_id"],
        "filename": record["filename"],
        "status": record["status"],
        "error_message": record.get("error_message"),
    }


@router.get("/resolve")
def chat_document_resolve(
    filename: str = Query(..., min_length=1),
    session_id: str = Query(..., min_length=1),
) -> dict:
    """
    Resolve an uploaded filename in this chat session to a file-open URL.
    Used when the UI only has the source title (e.g. older messages).
    """
    name = (filename or "").strip()
    sid = (session_id or "").strip()
    if not name or not sid:
        raise HTTPException(status_code=422, detail="filename and session_id are required")

    # Prefer exact filename match in this session (newest first).
    matches = [
        d
        for d in list_documents_for_session(sid)
        if (d.get("filename") or "").strip().lower() == name.lower()
        and (d.get("status") or "").lower() == "embedded"
    ]
    if not matches:
        # Also allow global docs with the same filename (admin knowledge uploads).
        matches = [
            d
            for d in list_documents()
            if (d.get("scope") or "global").lower() == "global"
            and (d.get("filename") or "").strip().lower() == name.lower()
            and (d.get("status") or "").lower() == "embedded"
        ]
    if not matches:
        raise HTTPException(status_code=404, detail="No matching document in this session")

    record = matches[0]
    doc_id = record["doc_id"]
    scope = (record.get("scope") or "global").strip().lower()
    qs = f"?session_id={sid}" if scope == "session" else f"?session_id={sid}"
    return {
        "doc_id": doc_id,
        "filename": record["filename"],
        "url": f"/chat/documents/{doc_id}/file{qs}",
    }


@router.get("/{doc_id}/file")
def chat_document_file(
    doc_id: str,
    session_id: str | None = Query(default=None),
) -> FileResponse:
    """
    Open/download the original uploaded file.

    - PDF/TXT → Content-Disposition: inline (Chrome opens in a new tab)
    - CSV/DOCX/PPTX → attachment (browser downloads; CSV opens in Excel)

    Session-scoped uploads require a matching session_id query param.
    Global (admin) uploads are open to anyone who has the UUID doc_id.
    """
    cleaned = (doc_id or "").strip()
    if not cleaned:
        raise HTTPException(status_code=422, detail="doc_id is required")

    record = get_document(cleaned)
    if not record:
        raise HTTPException(status_code=404, detail="Document not found")

    scope = (record.get("scope") or "global").strip().lower()
    if scope == "session":
        sid = (session_id or "").strip()
        owner = (record.get("session_id") or "").strip()
        if not sid or sid != owner:
            raise HTTPException(
                status_code=403,
                detail="This file belongs to another chat session.",
            )

    filename = record["filename"]
    path = stored_file_path(cleaned, filename)
    if not path.is_file():
        raise HTTPException(status_code=404, detail="File missing on disk")

    file_type = (record.get("file_type") or file_type_of(filename) or "").lower()
    media = _MIME_BY_EXT.get(file_type) or mimetypes.guess_type(filename)[0] or "application/octet-stream"
    disposition = "inline" if file_type in _INLINE_TYPES else "attachment"

    logger.info(
        "Serving chat document file doc_id=%s filename=%s disposition=%s session=%s",
        cleaned,
        filename,
        disposition,
        (session_id or "")[:36],
    )
    return FileResponse(
        path=str(path),
        media_type=media,
        filename=filename,
        content_disposition_type=disposition,
        headers={
            "Cache-Control": "private, max-age=300",
            "X-Content-Type-Options": "nosniff",
        },
    )
