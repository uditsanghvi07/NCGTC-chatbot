"""SQLite registry for uploaded documents (status tracking + purge)."""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from backend.db import db_session
from config import CHAT_DB_PATH

logger = logging.getLogger("ncgtc.documents.registry")

VALID_STATUSES = frozenset({"queued", "processing", "embedded", "failed"})
VALID_SCOPES = frozenset({"global", "session"})
_INITIALIZED_PATHS: set[str] = set()


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat()


def _ensure_scope_columns(conn) -> None:
    """Migration-safe add of scope + session_id for DBs created before Phase 3."""
    cols = {row[1] for row in conn.execute("PRAGMA table_info(documents)").fetchall()}
    if "scope" not in cols:
        conn.execute("ALTER TABLE documents ADD COLUMN scope TEXT NOT NULL DEFAULT 'global'")
        logger.info("Migrated documents table: added scope column")
    if "session_id" not in cols:
        conn.execute("ALTER TABLE documents ADD COLUMN session_id TEXT")
        logger.info("Migrated documents table: added session_id column")
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_documents_session_id ON documents(session_id)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_documents_scope ON documents(scope)"
    )


def init_documents_table(db_path: Path | None = None) -> None:
    with db_session(db_path) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS documents (
                doc_id TEXT PRIMARY KEY,
                filename TEXT NOT NULL,
                file_type TEXT NOT NULL,
                size_bytes INTEGER NOT NULL,
                status TEXT NOT NULL,
                error_message TEXT,
                uploaded_by TEXT,
                uploaded_at TEXT NOT NULL,
                scope TEXT NOT NULL DEFAULT 'global',
                session_id TEXT
            )
            """
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_documents_status ON documents(status)"
        )
        _ensure_scope_columns(conn)
    _INITIALIZED_PATHS.add(str(Path(db_path or CHAT_DB_PATH).resolve()))
    logger.info("documents table ready at %s", db_path or CHAT_DB_PATH)


def _ensure_table(db_path: Path | None = None) -> None:
    key = str(Path(db_path or CHAT_DB_PATH).resolve())
    if key not in _INITIALIZED_PATHS:
        init_documents_table(db_path)


def create_document(
    *,
    doc_id: str,
    filename: str,
    file_type: str,
    size_bytes: int,
    uploaded_by: str | None,
    status: str = "queued",
    scope: str = "global",
    session_id: str | None = None,
    db_path: Path | None = None,
) -> dict[str, Any]:
    if status not in VALID_STATUSES:
        raise ValueError(f"invalid status: {status}")
    if scope not in VALID_SCOPES:
        raise ValueError(f"invalid scope: {scope}")
    if scope == "session" and not (session_id or "").strip():
        raise ValueError("session_id is required when scope='session'")
    _ensure_table(db_path)
    uploaded_at = _utcnow()
    with db_session(db_path) as conn:
        _ensure_scope_columns(conn)
        conn.execute(
            """
            INSERT INTO documents (
                doc_id, filename, file_type, size_bytes, status,
                error_message, uploaded_by, uploaded_at, scope, session_id
            ) VALUES (?, ?, ?, ?, ?, NULL, ?, ?, ?, ?)
            """,
            (
                doc_id,
                filename,
                file_type,
                size_bytes,
                status,
                uploaded_by,
                uploaded_at,
                scope,
                (session_id or "").strip() or None,
            ),
        )
    return get_document(doc_id, db_path=db_path)  # type: ignore[return-value]


def update_status(
    doc_id: str,
    status: str,
    *,
    error_message: str | None = None,
    db_path: Path | None = None,
) -> None:
    if status not in VALID_STATUSES:
        raise ValueError(f"invalid status: {status}")
    _ensure_table(db_path)
    with db_session(db_path) as conn:
        conn.execute(
            """
            UPDATE documents
            SET status = ?, error_message = ?
            WHERE doc_id = ?
            """,
            (status, error_message, doc_id),
        )


def get_document(doc_id: str, db_path: Path | None = None) -> dict[str, Any] | None:
    _ensure_table(db_path)
    with db_session(db_path) as conn:
        row = conn.execute(
            "SELECT * FROM documents WHERE doc_id = ?",
            (doc_id,),
        ).fetchone()
    return dict(row) if row else None


def list_documents(db_path: Path | None = None) -> list[dict[str, Any]]:
    _ensure_table(db_path)
    with db_session(db_path) as conn:
        rows = conn.execute(
            "SELECT * FROM documents ORDER BY uploaded_at DESC"
        ).fetchall()
    return [dict(r) for r in rows]


def list_documents_for_session(
    session_id: str,
    db_path: Path | None = None,
) -> list[dict[str, Any]]:
    _ensure_table(db_path)
    with db_session(db_path) as conn:
        rows = conn.execute(
            """
            SELECT * FROM documents
            WHERE scope = 'session' AND session_id = ?
            ORDER BY uploaded_at DESC
            """,
            (session_id,),
        ).fetchall()
    return [dict(r) for r in rows]


def list_stale_session_ids(
    *,
    older_than_iso: str,
    db_path: Path | None = None,
) -> list[str]:
    """
    Session ids that have session-scoped uploads AND whose chat session's
    last activity is older than `older_than_iso` (or the session row is gone).
    """
    _ensure_table(db_path)
    with db_session(db_path) as conn:
        rows = conn.execute(
            """
            SELECT DISTINCT d.session_id
            FROM documents d
            LEFT JOIN (
                SELECT
                    s.session_id,
                    COALESCE(MAX(m.created_at), s.created_at) AS last_active_at
                FROM sessions s
                LEFT JOIN messages m ON m.session_id = s.session_id
                GROUP BY s.session_id
            ) act ON act.session_id = d.session_id
            WHERE d.scope = 'session'
              AND d.session_id IS NOT NULL
              AND d.session_id != ''
              AND (
                    act.last_active_at IS NULL
                    OR act.last_active_at < ?
              )
            """,
            (older_than_iso,),
        ).fetchall()
    return [str(r["session_id"]) for r in rows if r["session_id"]]


def delete_document_row(doc_id: str, db_path: Path | None = None) -> bool:
    _ensure_table(db_path)
    with db_session(db_path) as conn:
        cur = conn.execute("DELETE FROM documents WHERE doc_id = ?", (doc_id,))
        return cur.rowcount > 0


def delete_documents_for_session(session_id: str, db_path: Path | None = None) -> int:
    _ensure_table(db_path)
    with db_session(db_path) as conn:
        cur = conn.execute(
            "DELETE FROM documents WHERE scope = 'session' AND session_id = ?",
            (session_id,),
        )
        return int(cur.rowcount)
