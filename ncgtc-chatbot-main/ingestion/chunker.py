"""Chunk scraped pages + linked documents with LangChain RecursiveCharacterTextSplitter."""

from __future__ import annotations

import hashlib
import logging
from typing import Any

from langchain_core.documents import Document
from langchain_text_splitters import RecursiveCharacterTextSplitter

from config import CHUNK_OVERLAP, CHUNK_SIZE
from rag.urls import canonical_public_url, citation_title, scheme_code_from_url

logger = logging.getLogger("ncgtc.ingest.chunker")


def stable_chunk_id(source_url: str, chunk_index: int) -> str:
    """Deterministic Chroma id so re-indexing the same source does not duplicate."""
    raw = f"{source_url}:{chunk_index}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def build_splitter(
    chunk_size: int = CHUNK_SIZE,
    chunk_overlap: int = CHUNK_OVERLAP,
) -> RecursiveCharacterTextSplitter:
    # Prefer paragraph/heading boundaries; " | " keeps table rows intact; raw char split last.
    return RecursiveCharacterTextSplitter(
        chunk_size=chunk_size,
        chunk_overlap=chunk_overlap,
        separators=["\n\n", "\n", " | ", ". ", " ", ""],
        length_function=len,
        is_separator_regex=False,
    )


def units_to_documents(units: list[dict[str, Any]]) -> list[Document]:
    """Convert extraction units (pages + docs) into LangChain Documents (pre-split)."""
    docs: list[Document] = []
    for unit in units:
        content = (unit.get("content") or "").strip()
        source_url = canonical_public_url(unit.get("source_url") or unit.get("url") or "")
        title = citation_title(unit.get("title") or "", source_url)
        kind = str(unit.get("source_type") or "html_page")
        if not content or not source_url:
            logger.warning(
                "Skipping unit with missing content/url: %s", source_url or "<unknown>"
            )
            continue
        if kind.startswith("linked_"):
            parent_url = canonical_public_url(unit.get("parent_url") or "") or str(
                unit.get("parent_url") or ""
            )
            scheme_code = str(unit.get("scheme_code") or "").strip().upper() or scheme_code_from_url(
                source_url, parent_url=parent_url
            )
            header = f"Official document: {title}\nURL: {source_url}"
            if scheme_code:
                header += f"\nScheme: {scheme_code}"
            if parent_url:
                header += f"\nProduct page: {parent_url}"
            if not content.startswith("Official document:"):
                content = f"{header}\n\n{content}"
        else:
            parent_url = canonical_public_url(unit.get("parent_url") or "") or str(
                unit.get("parent_url") or ""
            )
            scheme_code = str(unit.get("scheme_code") or "").strip().upper() or scheme_code_from_url(
                source_url, parent_url=parent_url
            )
        docs.append(
            Document(
                page_content=content,
                metadata={
                    "title": title,
                    "url": source_url,
                    "source_url": source_url,
                    "source": source_url,
                    "source_type": kind,
                    "content_hash": unit.get("content_hash") or "",
                    "scraped_at": unit.get("scraped_at") or "",
                    "scope": unit.get("scope") or "global",
                    "parent_url": parent_url,
                    "scheme_code": scheme_code,
                },
            )
        )
    return docs


def pages_to_documents(pages: list[dict[str, Any]]) -> list[Document]:
    """Backward-compatible wrapper: treat page records as html_page units."""
    units = []
    for page in pages:
        units.append(
            {
                "source_url": page.get("url") or "",
                "title": page.get("title") or "",
                "source_type": "html_page",
                "scraped_at": page.get("scraped_at") or "",
                "content": page.get("content") or "",
                "content_hash": page.get("content_hash") or "",
                "scope": "global",
            }
        )
    return units_to_documents(units)


def chunk_units(units: list[dict[str, Any]]) -> list[Document]:
    """
    Split extraction units into overlapping chunks.
    Each chunk keeps source_url, title, source_type, chunk_index, scope,
    and a stable chunk_id (hash of url + chunk_index).
    """
    base_docs = units_to_documents(units)
    if not base_docs:
        logger.info("No units available to chunk")
        return []

    splitter = build_splitter()
    chunks = splitter.split_documents(base_docs)

    # Re-index per source_url so chunk_index is stable across re-runs of the same source.
    per_source_index: dict[str, int] = {}
    for chunk in chunks:
        meta = dict(chunk.metadata or {})
        source_url = str(meta.get("source_url") or meta.get("url") or "")
        idx = per_source_index.get(source_url, 0)
        per_source_index[source_url] = idx + 1
        chunk_id = stable_chunk_id(source_url, idx)
        chunk.metadata = {
            "title": meta.get("title", ""),
            "url": source_url,
            "source_url": source_url,
            "source": source_url,
            "source_type": meta.get("source_type") or "html_page",
            "content_hash": meta.get("content_hash", ""),
            "scraped_at": meta.get("scraped_at", ""),
            "scope": meta.get("scope") or "global",
            "parent_url": meta.get("parent_url") or "",
            "scheme_code": meta.get("scheme_code") or "",
            "chunk_index": idx,
            "chunk_id": chunk_id,
        }

    logger.info(
        "Created %d chunks from %d units (chunk_size=%d overlap=%d)",
        len(chunks),
        len(base_docs),
        CHUNK_SIZE,
        CHUNK_OVERLAP,
    )
    return chunks


def chunk_pages(pages: list[dict[str, Any]]) -> list[Document]:
    """Backward-compatible: chunk HTML page records only."""
    return chunk_units(
        [
            {
                "source_url": p.get("url") or "",
                "title": p.get("title") or "",
                "source_type": "html_page",
                "scraped_at": p.get("scraped_at") or "",
                "content": p.get("content") or "",
                "content_hash": p.get("content_hash") or "",
                "scope": "global",
            }
            for p in pages
        ]
    )
