"""Admin document API routes (upload / status / list / delete)."""

from __future__ import annotations

import logging
import uuid

from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, Request, UploadFile

from backend.admin_auth import require_admin
from backend.rate_limit import is_preflight, limiter
from config import ALLOWED_UPLOAD_EXTENSIONS, MAX_UPLOAD_BYTES, RATE_LIMIT_UPLOAD
from documents.processor import process_document, purge_document, stored_file_path
from documents.registry import create_document, get_document, list_documents
from documents.upload_shared import file_type_of, safe_filename, save_upload_to_disk

logger = logging.getLogger("ncgtc.documents.routes")

router = APIRouter(prefix="/admin/documents", tags=["admin-documents"])


@router.post("/upload")
@limiter.limit(RATE_LIMIT_UPLOAD, methods=["POST"], exempt_when=is_preflight)
async def upload_document(
    request: Request,
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    admin: dict = Depends(require_admin),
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

    uploaded_by = admin.get("username") or "admin"
    create_document(
        doc_id=doc_id,
        filename=original,
        file_type=file_type,
        size_bytes=size_bytes,
        uploaded_by=uploaded_by,
        status="processing",
        scope="global",
        session_id=None,
    )

    background_tasks.add_task(process_document, doc_id)
    logger.info(
        "Queued upload doc_id=%s filename=%s size=%d uploaded_by=%s",
        doc_id,
        original,
        size_bytes,
        uploaded_by,
    )
    return {"doc_id": doc_id, "status": "processing"}


@router.get("")
def documents_list(_admin: dict = Depends(require_admin)) -> dict:
    return {"documents": list_documents()}


@router.delete("/{doc_id}")
def document_delete(doc_id: str, _admin: dict = Depends(require_admin)) -> dict:
    cleaned = (doc_id or "").strip()
    if not cleaned:
        raise HTTPException(status_code=422, detail="doc_id is required")
    result = purge_document(cleaned)
    if not result.get("purged"):
        reason = result.get("reason") or "not_found"
        if reason == "not_found":
            raise HTTPException(status_code=404, detail="Document not found")
        raise HTTPException(status_code=500, detail=f"Delete failed: {reason}")
    logger.info(
        "Admin deleted doc_id=%s filename=%s disk_removed=%s",
        cleaned,
        result.get("filename"),
        result.get("disk_removed"),
    )
    return result


@router.get("/{doc_id}/status")
def document_status(doc_id: str, _admin: dict = Depends(require_admin)) -> dict:
    record = get_document(doc_id)
    if not record:
        raise HTTPException(status_code=404, detail="Document not found")
    return record
