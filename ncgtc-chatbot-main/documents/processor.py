"""Background processing: extract → chunk/embed (or CSV structured path)."""

from __future__ import annotations

import logging
import shutil
import uuid
from pathlib import Path
from typing import Any

from langchain_core.documents import Document
from langchain_text_splitters import RecursiveCharacterTextSplitter

from config import CHUNK_OVERLAP, CHUNK_SIZE, UPLOADS_DIR
from documents.csv_structured import (
    dataframe_to_row_documents,
    delete_parquet,
    load_and_store_csv,
)
from documents.extractors import extract_text
from documents.registry import (
    create_document,
    delete_document_row,
    get_document,
    list_documents_for_session,
    update_status,
)
from documents.vectorstore import delete_by_doc_id, delete_by_session_id, embed_documents

logger = logging.getLogger("ncgtc.documents.processor")


def upload_dir(doc_id: str) -> Path:
    return UPLOADS_DIR / doc_id


def stored_file_path(doc_id: str, filename: str) -> Path:
    return upload_dir(doc_id) / filename


def _chunk_plain_text(
    text: str,
    *,
    doc_id: str,
    filename: str,
    uploaded_by: str | None,
    uploaded_at: str,
    file_type: str,
    scope: str,
    session_id: str | None,
) -> list[Document]:
    if not text.strip():
        return []
    base = Document(
        page_content=text,
        metadata={
            "doc_id": doc_id,
            "filename": filename,
            "uploaded_by": uploaded_by or "",
            "uploaded_at": uploaded_at,
            "title": filename,
            "source_type": file_type,
            "structured_data": False,
            "scope": scope,
            "session_id": session_id or "",
        },
    )
    splitter = RecursiveCharacterTextSplitter(
        chunk_size=CHUNK_SIZE,
        chunk_overlap=CHUNK_OVERLAP,
        separators=["\n\n", "\n", " | ", ". ", " ", ""],
        length_function=len,
    )
    chunks = splitter.split_documents([base])
    for idx, chunk in enumerate(chunks):
        meta = dict(chunk.metadata or {})
        meta["chunk_index"] = idx
        meta["doc_id"] = doc_id
        meta["filename"] = filename
        meta["uploaded_by"] = uploaded_by or ""
        meta["uploaded_at"] = uploaded_at
        meta["title"] = filename
        meta["scope"] = scope
        meta["session_id"] = session_id or ""
        chunk.metadata = meta
    return chunks


def ingest_global_file(
    path: Path,
    *,
    filename: str | None = None,
    uploaded_by: str = "local-ingest",
) -> str:
    """Embed a local file with no official website URL (scope=global).

    Never invents a source_url. Uses doc_id + filename only, via embed_documents().
    """
    src = Path(path)
    if not src.is_file():
        raise FileNotFoundError(str(src))
    name = filename or src.name
    file_type = (src.suffix or "").lstrip(".").lower() or "bin"
    doc_id = str(uuid.uuid4())
    dest = stored_file_path(doc_id, name)
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dest)
    create_document(
        doc_id=doc_id,
        filename=name,
        file_type=file_type,
        size_bytes=dest.stat().st_size,
        uploaded_by=uploaded_by,
        status="queued",
        scope="global",
        session_id=None,
    )
    process_document(doc_id)
    logger.info("ingest_global_file doc_id=%s filename=%s", doc_id, name)
    return doc_id


def process_document(doc_id: str) -> None:
    """Background entrypoint — updates status queued → processing → embedded/failed."""
    record = get_document(doc_id)
    if not record:
        logger.error("process_document: unknown doc_id=%s", doc_id)
        return

    filename = record["filename"]
    file_type = (record["file_type"] or "").lower()
    uploaded_by = record.get("uploaded_by")
    uploaded_at = record.get("uploaded_at") or ""
    scope = (record.get("scope") or "global").strip() or "global"
    session_id = (record.get("session_id") or "").strip() or None
    path = stored_file_path(doc_id, filename)

    update_status(doc_id, "processing")
    logger.info(
        "Processing doc_id=%s type=%s file=%s scope=%s session_id=%s",
        doc_id,
        file_type,
        filename,
        scope,
        session_id,
    )

    try:
        if not path.is_file():
            raise FileNotFoundError(f"Uploaded file missing on disk: {path}")

        if file_type == "csv":
            df, _parquet = load_and_store_csv(path, doc_id)
            docs = dataframe_to_row_documents(
                df,
                doc_id=doc_id,
                filename=filename,
                uploaded_by=uploaded_by,
                uploaded_at=uploaded_at,
                scope=scope,
                session_id=session_id,
            )
            if not docs:
                raise ValueError("CSV produced no row documents to embed")
            embed_documents(docs)
        else:
            text = extract_text(path, file_type)
            if not text.strip():
                raise ValueError("No extractable text found in document")
            chunks = _chunk_plain_text(
                text,
                doc_id=doc_id,
                filename=filename,
                uploaded_by=uploaded_by,
                uploaded_at=uploaded_at,
                file_type=file_type,
                scope=scope,
                session_id=session_id,
            )
            if not chunks:
                raise ValueError("Chunking produced zero chunks")
            embed_documents(chunks)

        update_status(doc_id, "embedded", error_message=None)
        logger.info("Embedded doc_id=%s successfully scope=%s", doc_id, scope)
    except Exception as exc:
        logger.exception("Failed processing doc_id=%s", doc_id)
        update_status(doc_id, "failed", error_message=str(exc)[:2000])


def purge_document(doc_id: str) -> dict[str, Any]:
    """
    Full privacy purge: disk files, Chroma chunks, CSV parquet, and DB row.
    Not a soft-delete / status flag.
    """
    record = get_document(doc_id)
    if not record:
        return {"doc_id": doc_id, "purged": False, "reason": "not_found"}

    filename = record.get("filename")
    disk_removed = False
    disk_error: str | None = None

    try:
        delete_by_doc_id(doc_id)
    except Exception:
        logger.exception("Vector purge failed for doc_id=%s — continuing disk/DB purge", doc_id)

    try:
        delete_parquet(doc_id)
    except Exception:
        logger.exception("Parquet purge failed for doc_id=%s — continuing disk/DB purge", doc_id)

    doc_dir = upload_dir(doc_id)
    if doc_dir.exists():
        try:
            shutil.rmtree(doc_dir)
            disk_removed = True
            logger.info("Removed upload directory %s", doc_dir)
        except Exception as exc:
            disk_error = str(exc)[:500]
            logger.exception("Failed to remove upload directory %s", doc_dir)
    else:
        disk_removed = True

    if not delete_document_row(doc_id):
        return {
            "doc_id": doc_id,
            "purged": False,
            "reason": "db_delete_failed",
            "filename": filename,
        }

    result: dict[str, Any] = {
        "doc_id": doc_id,
        "purged": True,
        "filename": filename,
        "disk_removed": disk_removed,
    }
    if disk_error:
        result["disk_warning"] = disk_error
    return result


def purge_session(session_id: str) -> dict[str, Any]:
    """
    Delete all session-scoped uploads for a chat session (vectors + disk + registry).
    Global knowledge is never touched.
    """
    sid = (session_id or "").strip()
    if not sid:
        return {"session_id": session_id, "purged": False, "reason": "empty_session_id"}

    docs = list_documents_for_session(sid)
    purged: list[str] = []
    for record in docs:
        doc_id = record["doc_id"]
        result = purge_document(doc_id)
        if result.get("purged"):
            purged.append(doc_id)

    # Also wipe any orphaned vectors that still carry this session_id.
    try:
        delete_by_session_id(sid)
    except Exception:
        logger.exception("Session vector wipe failed for session_id=%s", sid)

    logger.info(
        "purge_session session_id=%s docs_purged=%d",
        sid,
        len(purged),
    )
    return {"session_id": sid, "purged": True, "doc_ids": purged, "count": len(purged)}
