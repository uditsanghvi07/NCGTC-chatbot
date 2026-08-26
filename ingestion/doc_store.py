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

    def get(self, url: str) -> dict[str, Any] | None:
        return self._docs.get(url)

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
    ) -> dict[str, Any]:
        existing = self._docs.get(url)
        changed = existing is None or existing.get("content_hash") != content_hash
        record = {
            "title": title,
            "url": url,
            "local_path": str(local_path),
            "content_hash": content_hash,
            "doc_type": doc_type,
            "downloaded_at": downloaded_at or _utcnow_iso(),
            # Cleared whenever the underlying file changes so Step 2/3 knows to
            # re-extract + re-chunk; carried forward untouched otherwise.
            "extracted_hash": None if changed else (existing or {}).get("extracted_hash"),
            "chunk_ids": [] if changed else (existing or {}).get("chunk_ids") or [],
        }
        self._docs[url] = record
        return {"record": record, "changed": changed, "is_new": existing is None}

    def mark_embedded(self, url: str, chunk_ids: list[str]) -> None:
        doc = self._docs.get(url)
        if not doc:
            logger.warning("Cannot mark embedded — doc URL missing from store: %s", url)
            return
        doc["extracted_hash"] = doc.get("content_hash")
        doc["chunk_ids"] = chunk_ids
        doc["embedded_at"] = _utcnow_iso()

    def docs_needing_embed(self) -> list[dict[str, Any]]:
        pending: list[dict[str, Any]] = []
        for doc in self._docs.values():
            if doc.get("extracted_hash") != doc.get("content_hash"):
                pending.append(doc)
        return pending
