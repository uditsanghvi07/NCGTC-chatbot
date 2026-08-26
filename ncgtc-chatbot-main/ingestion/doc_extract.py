"""Extract clean text from crawled HTML pages and downloaded linked documents."""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from config import MIN_EXTRACTED_UNIT_CHARS
from documents.extractors.docx_ext import extract_text_docx
from documents.extractors.pdf_ext import extract_text_pdf
from rag.urls import canonical_public_url, citation_title, scheme_code_from_url

logger = logging.getLogger("ncgtc.ingest.doc_extract")


def _utcnow_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _source_type_for_doc(doc_type: str) -> str:
    kind = (doc_type or "").lower().lstrip(".")
    if kind == "pdf":
        return "linked_pdf"
    if kind in {"docx", "doc"}:
        return "linked_docx"
    return f"linked_{kind or 'unknown'}"


def _flag_if_short(unit: dict[str, Any], flagged: list[dict[str, Any]]) -> None:
    content = (unit.get("content") or "").strip()
    if len(content) < MIN_EXTRACTED_UNIT_CHARS:
        logger.warning(
            "SHORT_CONTENT flag source_url=%s source_type=%s chars=%d title=%r",
            unit.get("source_url"),
            unit.get("source_type"),
            len(content),
            (unit.get("title") or "")[:80],
        )
        flagged.append(
            {
                "source_url": unit.get("source_url"),
                "title": unit.get("title"),
                "source_type": unit.get("source_type"),
                "chars": len(content),
            }
        )


def pages_to_units(pages: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Convert cached HTML page records into extraction units."""
    units: list[dict[str, Any]] = []
    flagged: list[dict[str, Any]] = []
    for page in pages:
        url = canonical_public_url(page.get("url") or "")
        content = (page.get("content") or "").strip()
        if not url:
            continue
        scheme_code = scheme_code_from_url(url)
        unit = {
            "source_url": url,
            "title": page.get("title") or "",
            "source_type": "html_page",
            "scraped_at": page.get("scraped_at") or _utcnow_iso(),
            "content": content,
            "content_hash": page.get("content_hash") or "",
            "parent_url": url if scheme_code else "",
            "scheme_code": scheme_code,
        }
        _flag_if_short(unit, flagged)
        if content:
            units.append(unit)
    return units, flagged


def docs_to_units(docs: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """
    Extract text from downloaded PDF/DOCX/DOC files into extraction units.
    Reuses documents.extractors (PyMuPDF / python-docx) — never reimplements them.
    """
    units: list[dict[str, Any]] = []
    flagged: list[dict[str, Any]] = []

    for doc in docs:
        url = canonical_public_url(doc.get("url") or "")
        local_path = Path(doc.get("local_path") or "")
        doc_type = (doc.get("doc_type") or local_path.suffix.lstrip(".")).lower()
        title = citation_title(doc.get("title") or local_path.name or url, url)

        if not url or not local_path.is_file():
            logger.warning("Skipping doc missing url/file: url=%s path=%s", url, local_path)
            continue

        try:
            if doc_type == "pdf":
                content = extract_text_pdf(local_path)
            elif doc_type in {"docx", "doc"}:
                # python-docx only supports modern .docx containers; .doc may fail.
                content = extract_text_docx(local_path)
            else:
                logger.warning("Unsupported linked doc type=%s url=%s", doc_type, url)
                continue
        except Exception:
            logger.exception("Extraction failed for url=%s path=%s", url, local_path)
            flagged.append(
                {
                    "source_url": url,
                    "title": title,
                    "source_type": _source_type_for_doc(doc_type),
                    "chars": 0,
                    "error": "extraction_failed",
                }
            )
            continue

        content = (content or "").strip()
        parent_url = canonical_public_url(doc.get("parent_url") or "") or str(
            doc.get("parent_url") or ""
        )
        scheme_code = str(doc.get("scheme_code") or "").strip().upper() or scheme_code_from_url(
            url, parent_url=parent_url
        )
        if not content:
            content = (
                f"Official NCGTC PDF. Title: {title}. URL: {url}. "
                "This file is published on the NCGTC website. "
                "Open the URL to read the full circular or letter."
            )
        header_bits = [f"Official document: {title}", f"URL: {url}"]
        if scheme_code:
            header_bits.append(f"Scheme: {scheme_code}")
        if parent_url:
            header_bits.append(f"Product page: {parent_url}")
        content = "\n".join(header_bits) + "\n\n" + content
        unit = {
            "source_url": url,
            "title": title,
            "source_type": _source_type_for_doc(doc_type),
            "scraped_at": doc.get("downloaded_at") or _utcnow_iso(),
            "content": content,
            "content_hash": doc.get("content_hash") or "",
            "parent_url": parent_url,
            "scheme_code": scheme_code,
        }
        _flag_if_short(unit, flagged)
        units.append(unit)

    return units, flagged


def extract_all_units(
    pages: list[dict[str, Any]],
    docs: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Return (units, flagged_short) for pages + downloaded documents together."""
    page_units, page_flagged = pages_to_units(pages)
    doc_units, doc_flagged = docs_to_units(docs)
    units = page_units + doc_units
    flagged = page_flagged + doc_flagged
    logger.info(
        "Extracted units pages=%d docs=%d total=%d flagged_short=%d",
        len(page_units),
        len(doc_units),
        len(units),
        len(flagged),
    )
    return units, flagged
