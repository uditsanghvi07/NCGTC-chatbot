"""Output-layer guards: fabricated URL redaction and self-admission catch."""

from __future__ import annotations

import logging
import re

from config import OFFICIAL_CONTACT_URL, OFFICIAL_SITE_URL
from rag.citations import canonical_page_urls
from rag.urls import canonical_public_url

logger = logging.getLogger("ncgtc.rag.output_guard")

_NCGTC_URL_RE = re.compile(
    r"https?://(?:www\.)?ncgtc\.in/[^\s<>\]\"')]+",
    re.I,
)
_SOURCE_LINE_RE = re.compile(r"(?im)^\s*Sources?:\s*(.+)$")
_ADMISSION_RE = re.compile(
    r"(?is)\b("
    r"not applicable|"
    r"no specific source|"
    r"not provided in the current context|"
    r"no source (was )?(found|provided)|"
    r"not available in (the )?(current )?context|"
    r"not in (the )?context"
    r")\b"
)

NOT_FOUND_RESPONSE = (
    f"I couldn't find specific information about that in the available NCGTC content. "
    f"Please check the official website at {OFFICIAL_SITE_URL} or contact NCGTC via "
    f"{OFFICIAL_CONTACT_URL} for clarification."
)

UNVERIFIED_URL_NOTE = "link not verified — please check the official NCGTC website"


def allowed_urls_from_chunks(
    chunks: list,
    extra_sources: list[dict] | None = None,
) -> set[str]:
    allowed = {canonical_public_url(u) for u in canonical_page_urls()}
    allowed.add(canonical_public_url(OFFICIAL_SITE_URL.rstrip("/") + "/"))
    allowed.add(canonical_public_url(OFFICIAL_SITE_URL))
    allowed.add(canonical_public_url(OFFICIAL_CONTACT_URL))
    for chunk in chunks or []:
        url = canonical_public_url(getattr(chunk, "url", "") or "")
        if url:
            allowed.add(url)
        meta = getattr(chunk, "metadata", None) or {}
        for key in ("source_url", "url", "parent_url"):
            extra = canonical_public_url(str(meta.get(key) or ""))
            if extra:
                allowed.add(extra)
        content = getattr(chunk, "content", "") or ""
        for match in _NCGTC_URL_RE.findall(content):
            allowed.add(canonical_public_url(match.rstrip(".,);")))
    for src in extra_sources or []:
        url = canonical_public_url(str(src.get("url") or ""))
        if url:
            allowed.add(url)
    allowed.discard("")
    return allowed


def redact_unverified_urls(
    text: str,
    allowed: set[str],
    *,
    query: str = "",
) -> str:
    """Replace ncgtc.in URLs that are not in this turn's retrieved/canonical set."""

    def _replace(match: re.Match[str]) -> str:
        raw = match.group(0).rstrip(".,);")
        canon = canonical_public_url(raw)
        if canon in allowed:
            return match.group(0)
        # Prefix match: allow listed PDF vs trailing punctuation variants.
        if any(canon == a or canon.startswith(a.rstrip("/") + "/") for a in allowed):
            return match.group(0)
        logger.warning(
            "url_redaction query=%r fabricated_url=%s",
            (query or "")[:200],
            raw,
        )
        return UNVERIFIED_URL_NOTE

    return _NCGTC_URL_RE.sub(_replace, text or "")


def is_self_admission(text: str) -> bool:
    match = _SOURCE_LINE_RE.search(text or "")
    if not match:
        return False
    return bool(_ADMISSION_RE.search(match.group(1)))


def guard_final_answer(
    text: str,
    *,
    chunks: list | None = None,
    sources: list[dict] | None = None,
    query: str = "",
) -> str:
    """Apply self-admission discard, then URL allowlist redaction."""
    body = (text or "").strip()
    if not body:
        return body
    if is_self_admission(body):
        logger.warning(
            "self_admission catch query=%r source_line=%r",
            (query or "")[:200],
            (_SOURCE_LINE_RE.search(body).group(0) if _SOURCE_LINE_RE.search(body) else ""),
        )
        return NOT_FOUND_RESPONSE
    allowed = allowed_urls_from_chunks(list(chunks or []), extra_sources=sources)
    return redact_unverified_urls(body, allowed, query=query)
