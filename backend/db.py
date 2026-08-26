"""SQLite persistence for sessions + messages. History is never deleted by the app."""

from __future__ import annotations

import logging
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from config import CHAT_DB_PATH

logger = logging.getLogger("ncgtc.backend.db")

# NOTE: There is intentionally NO TTL / cleanup / delete-session logic here.
# Session history must persist for audit and product analytics.


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat()


def _connect(db_path: Path | None = None) -> sqlite3.Connection:
    path = Path(db_path or CHAT_DB_PATH)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


@contextmanager
def db_session(db_path: Path | None = None) -> Iterator[sqlite3.Connection]:
    conn = _connect(db_path)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db(db_path: Path | None = None) -> None:
    with db_session(db_path) as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS sessions (
                session_id TEXT PRIMARY KEY,
                user_id TEXT NULL,
                ip_address TEXT,
                location TEXT,
                user_agent TEXT,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id TEXT NOT NULL,
                role TEXT NOT NULL,
                content TEXT NOT NULL,
                created_at TEXT NOT NULL,
                FOREIGN KEY (session_id) REFERENCES sessions(session_id)
            );

            CREATE INDEX IF NOT EXISTS idx_messages_session_id
                ON messages(session_id);
            """
        )
        _ensure_display_name_column(conn)
    logger.info("SQLite ready at %s", db_path or CHAT_DB_PATH)


def _ensure_display_name_column(conn: sqlite3.Connection) -> None:
    """Migration for DBs created before display_name existed on sessions."""
    cols = {row[1] for row in conn.execute("PRAGMA table_info(sessions)").fetchall()}
    if "display_name" not in cols:
        conn.execute("ALTER TABLE sessions ADD COLUMN display_name TEXT")
        logger.info("Migrated sessions table: added display_name column")


def get_session(session_id: str, db_path: Path | None = None) -> dict[str, Any] | None:
    with db_session(db_path) as conn:
        row = conn.execute(
            "SELECT * FROM sessions WHERE session_id = ?",
            (session_id,),
        ).fetchone()
    return dict(row) if row else None


def ensure_session(
    *,
    session_id: str,
    user_id: str | None,
    ip_address: str,
    location: str,
    user_agent: str,
    display_name: str | None = None,
    db_path: Path | None = None,
) -> bool:
    """
    Create the session row if it does not exist.

    Returns True when a new session was created.
    Never deletes or overwrites historical rows.
    """
    existing = get_session(session_id, db_path=db_path)
    if existing:
        return False

    with db_session(db_path) as conn:
        _ensure_display_name_column(conn)
        conn.execute(
            """
            INSERT INTO sessions (
                session_id, user_id, ip_address, location, user_agent,
                created_at, display_name
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                session_id,
                user_id,
                ip_address,
                location,
                user_agent,
                _utcnow(),
                (display_name or "").strip() or None,
            ),
        )
    logger.info(
        "session created id=%s user_id=%s ip=%s location=%s display_name=%s",
        session_id,
        user_id,
        ip_address,
        location,
        display_name,
    )
    return True


def add_message(
    *,
    session_id: str,
    role: str,
    content: str,
    db_path: Path | None = None,
) -> int:
    if role not in {"user", "assistant", "system"}:
        raise ValueError(f"unsupported role: {role}")
    with db_session(db_path) as conn:
        cur = conn.execute(
            """
            INSERT INTO messages (session_id, role, content, created_at)
            VALUES (?, ?, ?, ?)
            """,
            (session_id, role, content, _utcnow()),
        )
        message_id = int(cur.lastrowid)
    return message_id


def update_session_location(
    session_id: str,
    location: str,
    db_path: Path | None = None,
) -> None:
    """Backfill location after the fact (see backend.main's background geo lookup)."""
    with db_session(db_path) as conn:
        conn.execute(
            "UPDATE sessions SET location = ? WHERE session_id = ?",
            (location, session_id),
        )


def update_session_display_name(
    session_id: str,
    display_name: str | None,
    db_path: Path | None = None,
) -> None:
    """Update the visitor display name shown in the admin sessions table."""
    cleaned = (display_name or "").strip() or None
    with db_session(db_path) as conn:
        _ensure_display_name_column(conn)
        conn.execute(
            "UPDATE sessions SET display_name = ? WHERE session_id = ?",
            (cleaned, session_id),
        )


def list_sessions(db_path: Path | None = None) -> list[dict[str, Any]]:
    """Session rows with message_count + last_active_at for the admin panel."""
    with db_session(db_path) as conn:
        rows = conn.execute(
            """
            SELECT
                s.session_id,
                s.user_id,
                s.display_name,
                s.ip_address,
                s.location,
                s.user_agent,
                s.created_at AS started_at,
                COUNT(m.id) AS message_count,
                COALESCE(MAX(m.created_at), s.created_at) AS last_active_at
            FROM sessions s
            LEFT JOIN messages m ON m.session_id = s.session_id
            GROUP BY s.session_id
            ORDER BY last_active_at DESC
            """
        ).fetchall()
    return [dict(r) for r in rows]


def list_session_messages(session_id: str, db_path: Path | None = None) -> list[dict[str, Any]]:
    with db_session(db_path) as conn:
        rows = conn.execute(
            """
            SELECT id, session_id, role, content, created_at
            FROM messages
            WHERE session_id = ?
            ORDER BY id ASC
            """,
            (session_id,),
        ).fetchall()
    return [dict(r) for r in rows]
