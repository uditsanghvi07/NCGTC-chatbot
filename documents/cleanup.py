"""Periodic cleanup of session-scoped uploaded documents after inactivity TTL."""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta, timezone

from config import SESSION_UPLOAD_TTL_HOURS
from documents.processor import purge_session
from documents.registry import list_stale_session_ids

logger = logging.getLogger("ncgtc.documents.cleanup")


def _cutoff_iso(ttl_hours: float) -> str:
    cutoff = datetime.now(timezone.utc) - timedelta(hours=ttl_hours)
    return cutoff.isoformat()


def run_session_upload_cleanup(*, ttl_hours: float = SESSION_UPLOAD_TTL_HOURS) -> dict:
    """
    Delete session-scoped chunks/docs for sessions inactive longer than TTL.
    Global knowledge is never deleted this way.
    """
    cutoff = _cutoff_iso(ttl_hours)
    stale = list_stale_session_ids(older_than_iso=cutoff)
    purged: list[str] = []
    for session_id in stale:
        try:
            result = purge_session(session_id)
            if result.get("purged"):
                purged.append(session_id)
                logger.info(
                    "TTL cleanup purged session_id=%s docs=%s",
                    session_id,
                    result.get("count"),
                )
        except Exception:
            logger.exception("TTL cleanup failed for session_id=%s", session_id)
    summary = {
        "cutoff": cutoff,
        "stale_found": len(stale),
        "purged": len(purged),
        "session_ids": purged,
    }
    logger.info("TTL cleanup summary %s", summary)
    return summary


async def session_cleanup_loop(
    *,
    interval_sec: float = 3600.0,
    ttl_hours: float = SESSION_UPLOAD_TTL_HOURS,
) -> None:
    """Hourly background task started from FastAPI lifespan."""
    logger.info(
        "Session upload cleanup loop started interval=%ss ttl_hours=%s",
        interval_sec,
        ttl_hours,
    )
    while True:
        try:
            await asyncio.to_thread(run_session_upload_cleanup, ttl_hours=ttl_hours)
        except Exception:
            logger.exception("Session upload cleanup loop iteration failed")
        await asyncio.sleep(interval_sec)
