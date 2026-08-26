"""Map local NCGTC MLI-list PDFs to scheme codes, titles, and official URLs."""

from __future__ import annotations

import re
import logging
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

logger = logging.getLogger("ncgtc.ingest.mli_lists")

# Longer tokens first so CGSMFI-2.0 wins over CGSMFI, ECLGS 5.0 over ECLGS.
_FILENAME_CODE_MAP: tuple[tuple[str, str], ...] = (
    ("CGSMFI-2.0", "CGSMFI2"),
    ("CGSMFI 2.0", "CGSMFI2"),
    ("MCGS-MSME", "MCGSMSME"),
    ("CGS-NPF", "CGSNPF"),
    ("CRGFTLIH", "CRGFSLIH"),
    ("CRGFSLIH", "CRGFSLIH"),
    ("LGSCATSS", "LGSCATSS"),
    ("LGSCAS", "LGSCAS"),
    ("CAECE", "CAECE"),
    ("CGFMU", "CGFMU"),
    ("CGFEL", "CGFEL"),
    ("CGFF", "CGFF"),
    ("CGFSD", "CGFSD"),
    ("CGSE", "CGSE"),
    ("CGSMFI", "MFI"),
    ("CGSSI", "CGFSI"),
    ("CGSS", "CGSS"),
    ("CRGSS", "CRGSS"),
    ("GSCD", "GSCD"),
    ("SEOE", "SEOE"),
    ("ECLGS) 5.0", "ECLGS5"),
    ("ECLGS 5.0", "ECLGS5"),
    ("(ECLGS)", "ECLGS"),
)

_LIST_HINT_RE = re.compile(
    r"(?i)mli.?list|list_of_registered|registered_mli|"
    r"list of (registered )?mlis|list of member"
)
_NOT_LIST_RE = re.compile(
    r"(?i)letter|undertaking|communication|format|information to mlis"
)


def is_duplicate_copy(path: Path) -> bool:
    return bool(re.search(r"\s\(\d+\)\.pdf$", path.name, re.I))


def parse_mli_list_filename(name: str) -> tuple[str, str] | None:
    """Return (scheme_code, human_title) from MLI_List_*.pdf, or None."""
    stem = Path(name).name
    if not stem.lower().endswith(".pdf"):
        return None
    body = stem[:-4]
    body = re.sub(r"\s*\(\d+\)$", "", body).strip()
    body = re.sub(r"^MLI_List_", "", body, flags=re.I)
    body = re.sub(r"_?2026-2027$", "", body).strip(" _")
    if not body:
        return None
    code = ""
    upper = body.upper()
    for token, mapped in _FILENAME_CODE_MAP:
        if token.upper() in upper:
            code = mapped
            break
    if not code:
        return None
    title = f"List of Registered MLIs — {body}"
    return code, title


def product_parent_url(pages: dict[str, Any], scheme_code: str) -> str:
    needle = f"/product-details/{scheme_code}/".lower()
    for url in pages:
        if needle in url.lower():
            return str(url)
    return ""


def _url_date_key(url: str) -> str:
    parts = [p for p in urlparse(url).path.split("/") if p]
    for part in parts:
        if re.fullmatch(r"20\d{6}", part):
            return part
    filename = parts[-1] if parts else ""
    match = re.match(r"^(\d{10,})", filename)
    if match:
        return match.group(1)
    return ""


def find_official_mli_url(
    docs: list[dict[str, Any]],
    *,
    scheme_code: str,
    parent_url: str = "",
) -> str:
    """Newest existing registered-MLI PDF for this scheme, if any."""
    wanted = (scheme_code or "").strip().upper()
    parent_l = (parent_url or "").lower()
    candidates: list[tuple[str, str]] = []
    for rec in docs:
        url = str(rec.get("url") or "")
        if not url.lower().endswith(".pdf"):
            continue
        rec_code = str(rec.get("scheme_code") or "").strip().upper()
        rec_parent = str(rec.get("parent_url") or "").lower()
        same = rec_code == wanted or (
            wanted and f"/product-details/{wanted.lower()}/" in rec_parent
        )
        if not same and parent_l and parent_l in rec_parent:
            same = True
        if not same:
            continue
        blob = f"{rec.get('title') or ''} {url}"
        if _NOT_LIST_RE.search(blob) or not _LIST_HINT_RE.search(blob):
            continue
        candidates.append((_url_date_key(url), url))
    if not candidates:
        return ""
    candidates.sort(key=lambda row: row[0], reverse=True)
    return candidates[0][1]


def local_mli_store_url(scheme_code: str) -> str:
    """Stable doc-store key for a locally provided MLI list (not a live website PDF).

    Path includes a YYYYMMDD folder so recency ranking prefers this file, and
    ``List_of_Registered_MLIs`` so enumeration recognizes it. Citations must
    rewrite this to the official product page (see rag.docs_enum._mli_cite_url).
    """
    code = (scheme_code or "").strip().upper()
    if not code:
        return ""
    return (
        f"https://www.ncgtc.in/content/products/0/20260901/"
        f"List_of_Registered_MLIs_{code}_2026-2027.pdf"
    )


def synthetic_mli_url(scheme_code: str) -> str:
    """Deprecated. Never invent an ncgtc.in URL for a local file."""
    logger.warning(
        "synthetic_mli_url refused for %s — ingest with scope=global and no source_url",
        scheme_code,
    )
    return ""
