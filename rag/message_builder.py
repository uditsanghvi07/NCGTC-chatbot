"""Assemble OpenAI chat messages from intent + context + history."""

from __future__ import annotations

import logging
import re
from typing import Any, Sequence

from config import MAX_HISTORY_TURNS
from rag.prompts import (
    format_context_block,
    grounded_system_message,
    ungrounded_system_message,
)
from rag.types import Intent, RetrievedChunk

logger = logging.getLogger("ncgtc.rag.messages")

_ALLOWED_ROLES = frozenset({"user", "assistant", "system"})


def _normalize_history(
    history: Sequence[dict[str, Any]] | None,
    max_turns: int,
    *,
    active_upload_names: Sequence[str] | None = None,
) -> list[dict[str, str]]:
    """Keep the last `max_turns` user/assistant messages; drop invalid roles/content.

    When answering about a specific uploaded file, drop older assistant turns that
    clearly discuss a different uploaded filename so prior invoice/PDF answers do
    not override the new document in CONTEXT.
    """
    if not history:
        return []

    cleaned: list[dict[str, str]] = []
    for item in history:
        if not isinstance(item, dict):
            continue
        role = str(item.get("role", "")).strip().lower()
        content = item.get("content")
        if role not in {"user", "assistant"}:
            continue
        if content is None:
            continue
        text = str(content).strip()
        if not text:
            continue
        cleaned.append({"role": role, "content": text})

    if max_turns > 0:
        cleaned = cleaned[-max_turns:]

    active = {n.lower() for n in (active_upload_names or []) if n}
    if not active:
        return cleaned

    # Filenames mentioned via "Attached: X — ready" or Source: X.pdf in history.
    filtered: list[dict[str, str]] = []
    for msg in cleaned:
        text = msg["content"]
        lower = text.lower()
        # Keep attach notices for the active file; drop attach notices for others.
        if lower.startswith("attached:"):
            if any(name in lower for name in active):
                filtered.append(msg)
            continue
        # Drop assistant answers whose cited source is a different upload.
        if msg["role"] == "assistant":
            other_pdf = re.findall(r"([\w.\-]+\.(?:pdf|docx?|csv|txt))", text, flags=re.I)
            if other_pdf and not any(p.lower() in active for p in other_pdf):
                # Only drop if none of the mentioned files are the active ones.
                if not any(name in lower for name in active):
                    continue
        filtered.append(msg)
    return filtered


def _active_upload_names(chunks: Sequence[RetrievedChunk]) -> list[str]:
    names: list[str] = []
    seen: set[str] = set()
    for chunk in chunks:
        meta = chunk.metadata or {}
        name = str(meta.get("filename") or chunk.title or "").strip()
        if name and (meta.get("doc_id") or meta.get("filename")) and name.lower() not in seen:
            seen.add(name.lower())
            names.append(name)
    return names


def _select_system_prompt(intent: Intent, chunks: Sequence[RetrievedChunk]) -> str:
    if intent == "grounded":
        context = format_context_block(list(chunks))
        return grounded_system_message(context)

    hint_map = {
        "conversational": "conversational",
        "sensitive": "sensitive",
        "no_match": "no_match",
    }
    hint = hint_map.get(intent, "no_match")
    return ungrounded_system_message(hint)


def build_messages(
    query: str,
    chunks: Sequence[RetrievedChunk] | None,
    intent: Intent,
    history: Sequence[dict[str, Any]] | None = None,
    *,
    max_history_turns: int = MAX_HISTORY_TURNS,
) -> list[dict[str, str]]:
    """
    Build OpenAI chat messages:

    [system prompt with context/hint] + last N history turns + new user message.

    For non-grounded intents, retrieved chunks are ignored so facts cannot leak in.
    """
    cleaned_query = (query or "").strip()
    if not cleaned_query:
        raise ValueError("query must be a non-empty string")

    if intent not in {"conversational", "sensitive", "no_match", "grounded"}:
        raise ValueError(f"unsupported intent: {intent!r}")

    safe_chunks: list[RetrievedChunk] = list(chunks or []) if intent == "grounded" else []
    if intent == "grounded" and not safe_chunks:
        # Structural safety: never send grounded prompt without context
        logger.warning(
            "build_messages: intent=grounded but no chunks — downgrading to no_match prompt"
        )
        intent = "no_match"

    system_content = _select_system_prompt(intent, safe_chunks)
    active_names = _active_upload_names(safe_chunks) if intent == "grounded" else []
    messages: list[dict[str, str]] = [{"role": "system", "content": system_content}]
    messages.extend(
        _normalize_history(
            history,
            max_history_turns,
            active_upload_names=active_names,
        )
    )
    messages.append({"role": "user", "content": cleaned_query})

    logger.info(
        "build_messages: intent=%s history_turns=%d context_chunks=%d active_uploads=%s",
        intent,
        max(0, len(messages) - 2),
        len(safe_chunks),
        active_names,
    )
    return messages
