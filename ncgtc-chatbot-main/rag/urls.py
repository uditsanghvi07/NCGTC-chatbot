"""Canonical public URLs for NCGTC website pages and crawled PDFs."""

from __future__ import annotations

import json
import logging
import re
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from urllib.parse import unquote, urlparse, urlunparse

_NCGTC_HOSTS = {"ncgtc.in", "www.ncgtc.in"}
_LOCAL_HASH_RE = re.compile(
    r"(?:file:/*downloaded_docs[/\\]|downloaded_docs[/\\]|[\\/])"
    r"([a-f0-9]{24})\.(pdf|docx?)$",
    re.I,
)
_HASH_FILENAME_RE = re.compile(r"^[a-f0-9]{20,}\.(pdf|docx?)$", re.I)
_TRAILING_ASSET_HASH_RE = re.compile(r"_[0-9a-f]{8,}$", re.I)
_YMD_RE = re.compile(r"^20\d{6}$")

logger = logging.getLogger("ncgtc.rag.urls")

_SECTION_LABELS = {
    "whatsnew": "What's New",
    "circulars": "Circular",
    "products": "Product document",
    "policiesfinancials": "Policies & financials",
}


def canonical_public_url(url: str) -> str:
    """Normalize a stored source URL for citation and click-through.

    Maps local ``file://downloaded_docs/<hash>.pdf`` records back to the official
    ncgtc.in PDF path, collapses ``ncgtc.in//content/...`` double slashes, forces
    https for ncgtc.in, and leaves relative upload paths (``/chat/documents/...``)
    unchanged.
    """
    raw = (url or "").strip()
    if not raw:
        return ""
    if raw.startswith("/"):
        return raw

    mapped = _map_local_download(raw)
    if mapped:
        raw = mapped

    parsed = urlparse(raw)
    if parsed.scheme not in {"http", "https"}:
        mapped = _map_local_download(raw)
        return mapped or raw

    path = re.sub(r"/{2,}", "/", (parsed.path or "/").replace("\\", "/"))
    if not path.startswith("/"):
        path = "/" + path

    host = (parsed.hostname or "").lower()
    if host in _NCGTC_HOSTS:
        scheme = "https"
        netloc = "www.ncgtc.in"
    else:
        scheme = parsed.scheme
        netloc = parsed.netloc

    return urlunparse((scheme, netloc, path, "", parsed.query, ""))


def is_public_http_url(url: str) -> bool:
    u = canonical_public_url(url)
    return u.startswith("http://") or u.startswith("https://")


def is_official_pdf_url(url: str) -> bool:
    u = canonical_public_url(url).lower()
    return u.startswith("https://www.ncgtc.in/") and u.endswith(".pdf")


_PRODUCT_DETAILS_CODE_RE = re.compile(r"/product-details/([^/]+)/?", re.I)
# Longest-first so ECLGS5 wins over ECLGS and CGSMFI2 over CGSMFI.
_KNOWN_SCHEME_CODES = tuple(
    sorted(
        {
            "MCGSMSME",
            "LGSCATSS",
            "CRGFTLIH",
            "CRGFSLIH",
            "CGSMFI2",
            "CGSNPF",
            "ECLGS5",
            "LGSCAS",
            "MCGSMSME",
            "CGFMU",
            "CGFSI",
            "CGSSI",
            "CRGSS",
            "CGSMFI",
            "CGFEL",
            "CGFSD",
            "CGSS",
            "CGSE",
            "SEOE",
            "CAECE",
            "GSCD",
            "CGFF",
            "ECLGS",
            "MFI",
        },
        key=len,
        reverse=True,
    )
)


def scheme_code_from_url(url: str, parent_url: str = "") -> str:
    """Scheme code from a product-details page, or from a PDF's parent / filename."""
    for candidate in (parent_url, url):
        raw = canonical_public_url(candidate) or candidate
        if not raw:
            continue
        match = _PRODUCT_DETAILS_CODE_RE.search(urlparse(raw).path or "")
        if match:
            return match.group(1).upper()
    public = canonical_public_url(url) or url
    filename = unquote((urlparse(public).path or "").rsplit("/", 1)[-1])
    stem = re.sub(r"\.(pdf|docx?)$", "", filename, flags=re.I)
    for code in _KNOWN_SCHEME_CODES:
        if re.match(rf"{re.escape(code)}(?:$|[_.\-])", stem, re.I):
            return code.upper()
    return ""


def citation_title(stored_title: str, url: str) -> str:
    """Human-readable document title for citations and ranking."""
    t = (stored_title or "").strip()
    public = canonical_public_url(url)
    human = human_title_from_url(public)
    if not t or _looks_like_storage_filename(t):
        return human or t or "NCGTC document"
    if t.lower().endswith((".pdf", ".docx", ".doc")):
        return _humanize_filename(t) or human or t
    return t


def human_title_from_url(url: str) -> str:
    public = canonical_public_url(url)
    if not public:
        return ""
    path = unquote(urlparse(public).path or "")
    parts = [p for p in path.split("/") if p]
    if not parts:
        return ""
    filename = parts[-1]
    stem_title = _humanize_filename(filename)
    if stem_title and not _looks_like_storage_filename(filename):
        return stem_title

    section = ""
    dated = ""
    for part in parts:
        key = part.lower()
        if key in _SECTION_LABELS:
            section = _SECTION_LABELS[key]
        if _YMD_RE.match(part):
            dated = _format_ymd(part)
    label = " ".join(x for x in (section, dated) if x)
    return label or stem_title or filename


def rewrite_chunk_metadata(meta: dict) -> dict:
    """Copy metadata with canonical public URL + readable title."""
    out = dict(meta or {})
    raw = str(out.get("source_url") or out.get("url") or out.get("source") or "")
    url = canonical_public_url(raw)
    parent = canonical_public_url(str(out.get("parent_url") or "")) or str(out.get("parent_url") or "")
    if parent:
        out["parent_url"] = parent
    if url:
        out["source_url"] = url
        out["url"] = url
        out["source"] = url
        out["title"] = citation_title(str(out.get("title") or ""), url)
    if not str(out.get("scheme_code") or "").strip():
        code = scheme_code_from_url(url or raw, parent_url=parent)
        if code:
            out["scheme_code"] = code
    else:
        out["scheme_code"] = str(out.get("scheme_code") or "").strip().upper()
    return out


def append_missing_document_urls(
    text: str,
    sources: list[dict],
    *,
    query: str = "",
    already_selected: bool = False,
) -> str:
    """Append only the citation policy's selected official URL(s)."""
    from rag.citations import append_citation_urls

    return append_citation_urls(
        text, sources, query=query, already_selected=already_selected
    )


def _looks_like_storage_filename(name: str) -> bool:
    base = (name or "").strip().rsplit("/", 1)[-1].rsplit("\\", 1)[-1]
    return bool(_HASH_FILENAME_RE.match(base) or base.lower().startswith("file:"))


def _humanize_filename(name: str) -> str:
    base = unquote((name or "").strip())
    base = base.rsplit("/", 1)[-1].rsplit("\\", 1)[-1]
    if not base:
        return ""
    stem = re.sub(r"\.(pdf|docx?)$", "", base, flags=re.I)
    stem = _TRAILING_ASSET_HASH_RE.sub("", stem)
    if _HASH_FILENAME_RE.match(base) or re.fullmatch(r"\d+", stem or ""):
        return ""
    words = re.sub(r"[_-]+", " ", stem).strip()
    words = re.sub(r"\s+", " ", words)
    words = re.sub(r"\s+dated\s+\d{8}$", "", words, flags=re.I)
    if not words:
        return ""
    return words


_PRODUCT_PAGE_ALIASES = {
    "CRGFTLIH": "CRGFSLIH",
    "CGSMFI": "MFI",
    "CGSSI": "CGFSI",
    "CGSEL": "CGFEL",
}


@lru_cache(maxsize=1)
def _scraped_product_pages() -> dict[str, str]:
    """scheme_code -> full live product-details URL from the last crawl."""
    try:
        from config import SCRAPED_PAGES_PATH
    except Exception:
        return {}
    path = Path(SCRAPED_PAGES_PATH)
    if not path.is_file():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        logger.exception("Could not read scraped pages for product URLs")
        return {}
    pages = raw.get("pages", raw)
    if not isinstance(pages, dict):
        return {}
    out: dict[str, str] = {}
    for url in pages:
        match = _PRODUCT_DETAILS_CODE_RE.search(str(url) or "")
        if not match:
            continue
        code = match.group(1).upper()
        canon = canonical_public_url(str(url))
        if canon and (code not in out or len(canon) > len(out[code])):
            out[code] = canon
    return out


def official_product_page(scheme_code: str) -> str:
    """Complete product-details URL, including slug parentheses."""
    code = (scheme_code or "").strip().upper()
    if not code:
        return ""
    pages = _scraped_product_pages()
    if code in pages:
        return pages[code]
    mapped = _PRODUCT_PAGE_ALIASES.get(code, code)
    if mapped in pages:
        return pages[mapped]
    return f"https://www.ncgtc.in/en/product-details/{mapped}/"


def _format_ymd(value: str) -> str:
    try:
        return datetime.strptime(value, "%Y%m%d").strftime("%d %b %Y")
    except ValueError:
        return value


@lru_cache(maxsize=1)
def _local_doc_maps() -> tuple[dict[str, str], dict[str, str]]:
    """hash24 -> public URL, normalized local path -> public URL."""
    by_hash: dict[str, str] = {}
    by_path: dict[str, str] = {}
    try:
        from config import DOWNLOADED_DOCS_INDEX_PATH
    except Exception:
        return by_hash, by_path

    path = Path(DOWNLOADED_DOCS_INDEX_PATH)
    if not path.is_file():
        return by_hash, by_path
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        logger.exception("Failed reading downloaded docs index at %s", path)
        return by_hash, by_path

    docs = raw.get("docs", raw if isinstance(raw, dict) else {})
    if not isinstance(docs, dict):
        return by_hash, by_path

    for key, record in docs.items():
        rec = record if isinstance(record, dict) else {}
        public = _collapse_http_url(str(rec.get("url") or key or ""))
        if not public.startswith("http"):
            continue
        local = str(rec.get("local_path") or "")
        if local:
            by_path[_norm_fs(local)] = public
            stem = Path(local.replace("\\", "/")).stem.lower()
            if re.fullmatch(r"[a-f0-9]{24}", stem):
                by_hash[stem] = public
        m = _LOCAL_HASH_RE.search(local.replace("\\", "/"))
        if m:
            by_hash[m.group(1).lower()] = public
    logger.info(
        "Loaded local PDF URL map hashes=%d paths=%d",
        len(by_hash),
        len(by_path),
    )
    return by_hash, by_path


def _collapse_http_url(url: str) -> str:
    raw = (url or "").strip()
    if not raw.startswith("http"):
        return raw
    parsed = urlparse(raw)
    if parsed.scheme not in {"http", "https"}:
        return raw
    path = re.sub(r"/{2,}", "/", parsed.path or "/")
    if not path.startswith("/"):
        path = "/" + path
    host = (parsed.hostname or "").lower()
    if host in _NCGTC_HOSTS:
        return urlunparse(("https", "www.ncgtc.in", path, "", parsed.query, ""))
    return urlunparse((parsed.scheme, parsed.netloc, path, "", parsed.query, ""))


def _norm_fs(value: str) -> str:
    return (value or "").replace("\\", "/").lower()


def _map_local_download(raw: str) -> str:
    text = (raw or "").strip()
    if not text:
        return ""
    by_hash, by_path = _local_doc_maps()
    norm = _norm_fs(text)
    if norm in by_path:
        return by_path[norm]
    match = _LOCAL_HASH_RE.search(text.replace("\\", "/"))
    if not match:
        match = _HASH_FILENAME_RE.match(text.rsplit("/", 1)[-1].rsplit("\\", 1)[-1])
        if match:
            digest = text.rsplit("/", 1)[-1].rsplit("\\", 1)[-1].split(".", 1)[0].lower()
            return by_hash.get(digest, "")
        return ""
    return by_hash.get(match.group(1).lower(), "")
