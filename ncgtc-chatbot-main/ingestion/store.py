"""Local JSON document store for scraped pages (URL-keyed cache)."""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ingestion.cleaner import content_fingerprint

logger = logging.getLogger("ncgtc.ingest.store")


def _utcnow_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class PageStore:
    """Persist scraped pages to data/scraped_pages.json keyed by canonical URL."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._pages: dict[str, dict[str, Any]] = {}
        self.load()

    def load(self) -> None:
        if not self.path.exists():
            self._pages = {}
            logger.info("No existing page store at %s — starting empty", self.path)
            return
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            pages = raw.get("pages", raw if isinstance(raw, dict) else {})
            if not isinstance(pages, dict):
                raise ValueError("scraped_pages.json must be an object keyed by URL")
            self._pages = pages
            logger.info("Loaded %d cached pages from %s", len(self._pages), self.path)
        except Exception:
            logger.exception("Failed to load page store from %s", self.path)
            raise

    def save(self) -> None:
        payload = {
            "updated_at": _utcnow_iso(),
            "count": len(self._pages),
            "pages": self._pages,
        }
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(self.path)
        logger.info("Saved %d pages to %s", len(self._pages), self.path)

    def get(self, url: str) -> dict[str, Any] | None:
        return self._pages.get(url)

    def all_pages(self) -> list[dict[str, Any]]:
        return list(self._pages.values())

    def urls(self) -> list[str]:
        return list(self._pages.keys())

    def upsert_page(
        self,
        *,
        url: str,
        title: str,
        content: str,
        scraped_at: str | None = None,
    ) -> dict[str, Any]:
        fingerprint = content_fingerprint(content)
        existing = self._pages.get(url)
        changed = existing is None or existing.get("content_hash") != fingerprint

        record = {
            "title": title,
            "url": url,
            "content": content,
            "content_hash": fingerprint,
            "scraped_at": scraped_at or _utcnow_iso(),
            "embedded_hash": (existing or {}).get("embedded_hash"),
            "chunk_ids": (existing or {}).get("chunk_ids") or [],
        }
        self._pages[url] = record
        return {"record": record, "changed": changed, "is_new": existing is None}

    def mark_embedded(self, url: str, chunk_ids: list[str]) -> None:
        page = self._pages.get(url)
        if not page:
            logger.warning("Cannot mark embedded — URL missing from store: %s", url)
            return
        page["embedded_hash"] = page.get("content_hash")
        page["chunk_ids"] = chunk_ids
        page["embedded_at"] = _utcnow_iso()

    def pages_needing_embed(self) -> list[dict[str, Any]]:
        pending: list[dict[str, Any]] = []
        for page in self._pages.values():
            if not page.get("content"):
                continue
            if page.get("embedded_hash") != page.get("content_hash"):
                pending.append(page)
        return pending
