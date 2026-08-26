"""Local JSON document store for downloaded PDF/DOCX/DOC files (URL-keyed cache)."""

from __future__ import annotations

import hashlib
import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

logger = logging.getLogger("ncgtc.ingest.doc_store")


def _utcnow_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def url_hash(url: str) -> str:
    """Stable short hash used as the on-disk filename for a document URL."""
    return hashlib.sha256(url.encode("utf-8")).hexdigest()[:24]


class DocStore:
    """Persist downloaded-document metadata to a JSON index keyed by canonical URL."""

    def __init__(self, path: Path, download_dir: Path) -> None:
        self.path = path
        self.download_dir = download_dir
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.download_dir.mkdir(parents=True, exist_ok=True)
        self._docs: dict[str, dict[str, Any]] = {}
        self.load()

    def load(self) -> None:
        if not self.path.exists():
            self._docs = {}
            logger.info("No existing doc store at %s — starting empty", self.path)
            return
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            docs = raw.get("docs", raw if isinstance(raw, dict) else {})
            if not isinstance(docs, dict):
                raise ValueError("downloaded_docs_index.json must be an object keyed by URL")
            self._docs = docs
            logger.info("Loaded %d cached documents from %s", len(self._docs), self.path)
        except Exception:
            logger.exception("Failed to load doc store from %s", self.path)
            raise

    def save(self) -> None:
        payload = {
            "updated_at": _utcnow_iso(),
            "count": len(self._docs),
            "docs": self._docs,
        }
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(self.path)
        logger.info("Saved %d documents to %s", len(self._docs), self.path)

    def _resolve_key(self, url: str) -> str | None:
        """Find the stored dict key for `url`, including canonicalization drift.

        Shared by get() and mark_embedded() so crawl-time keys (uppercase .PDF,
        http vs https, extra slashes) still match embed-phase canonical URLs.
        """
        if not url:
            return None
        if url in self._docs:
            return url
        try:
            from rag.urls import canonical_public_url

            canon = canonical_public_url(url)
            if canon and canon in self._docs:
                return canon
            for key in self._docs:
                if canonical_public_url(key) == canon:
                    return key
        except Exception:
            return None
        return None

    def get(self, url: str) -> dict[str, Any] | None:
        key = self._resolve_key(url)
        return self._docs.get(key) if key else None

    def all_docs(self) -> list[dict[str, Any]]:
        return list(self._docs.values())

    def urls(self) -> list[str]:
        return list(self._docs.keys())

    def local_path_for(self, url: str, ext: str) -> Path:
        return self.download_dir / f"{url_hash(url)}{ext}"

    def upsert_doc(
        self,
        *,
        url: str,
        title: str,
        local_path: Path,
        content_hash: str,
        doc_type: str,
        downloaded_at: str | None = None,
        parent_url: str = "",
        scheme_code: str = "",
    ) -> dict[str, Any]:
        resolved = self._resolve_key(url)
        existing = self._docs.get(resolved) if resolved else None
        changed = existing is None or existing.get("content_hash") != content_hash
        parent = (parent_url or "").strip() or str((existing or {}).get("parent_url") or "")
        code = (scheme_code or "").strip().upper() or str((existing or {}).get("scheme_code") or "")
        if not code and (url or parent):
            try:
                from rag.urls import scheme_code_from_url

                code = scheme_code_from_url(url, parent_url=parent)
            except Exception:
                code = ""
        record = {
            "title": title,
            "url": url,
            "local_path": str(local_path),
            "content_hash": content_hash,
            "doc_type": doc_type,
            "downloaded_at": downloaded_at or (existing or {}).get("downloaded_at") or _utcnow_iso(),
            "extracted_hash": None if changed else (existing or {}).get("extracted_hash"),
            "chunk_ids": [] if changed else (existing or {}).get("chunk_ids") or [],
            "parent_url": parent,
            "scheme_code": code,
        }
        if existing and existing.get("embedded_at") and not changed:
            record["embedded_at"] = existing.get("embedded_at")
        if resolved and resolved != url:
            del self._docs[resolved]
        self._docs[url] = record
        return {"record": record, "changed": changed, "is_new": existing is None}

    def mark_embedded(self, url: str, chunk_ids: list[str]) -> None:
        resolved_key = self._resolve_key(url)
        if resolved_key is None:
            logger.warning("Cannot mark embedded — doc URL missing from store: %s", url)
            return
        doc = self._docs[resolved_key]
        doc["extracted_hash"] = doc.get("content_hash")
        doc["chunk_ids"] = chunk_ids
        doc["embedded_at"] = _utcnow_iso()

    def docs_needing_embed(self) -> list[dict[str, Any]]:
        pending: list[dict[str, Any]] = []
        for doc in self._docs.values():
            if doc.get("extracted_hash") != doc.get("content_hash"):
                pending.append(doc)
        return pending
