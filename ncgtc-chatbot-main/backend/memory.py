"""In-process buffer memory for recent chat turns (MVP)."""

from __future__ import annotations

import logging
import threading
from typing import Any

from config import MAX_HISTORY_TURNS

logger = logging.getLogger("ncgtc.backend.memory")

# MVP: simple in-process dict keyed by session_id.
# TODO(scale): move this buffer to Redis (or similar) when we run more than one
# server instance — in-memory state will not be shared across processes/hosts.
_LOCK = threading.Lock()
_BUFFERS: dict[str, list[dict[str, str]]] = {}


def get_history(session_id: str, *, max_turns: int = MAX_HISTORY_TURNS) -> list[dict[str, str]]:
    """Return the last `max_turns` user/assistant messages for the session."""
    with _LOCK:
        turns = list(_BUFFERS.get(session_id, []))
    if max_turns > 0:
        turns = turns[-max_turns:]
    return turns


def append_turn(session_id: str, role: str, content: str, *, max_turns: int = MAX_HISTORY_TURNS) -> None:
    if role not in {"user", "assistant"}:
        return
    text = (content or "").strip()
    if not text:
        return
    with _LOCK:
        buf = _BUFFERS.setdefault(session_id, [])
        buf.append({"role": role, "content": text})
        if max_turns > 0 and len(buf) > max_turns:
            _BUFFERS[session_id] = buf[-max_turns:]
    logger.debug("memory append session=%s role=%s chars=%d", session_id, role, len(text))


def clear_buffer(session_id: str) -> None:
    """Clear only the in-memory buffer. Does NOT touch SQLite history."""
    with _LOCK:
        _BUFFERS.pop(session_id, None)


def snapshot() -> dict[str, Any]:
    """Debug helper for tests."""
    with _LOCK:
        return {k: list(v) for k, v in _BUFFERS.items()}
