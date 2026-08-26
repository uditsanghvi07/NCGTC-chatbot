#!/usr/bin/env python3
"""One-time re-key of downloaded_docs_index.json onto canonical URLs.

Stale crawl keys (http vs https, .PDF vs .pdf) stay forever on cache Path B
unless we move the record. mark_embedded() then misses the embed-phase URL.

Usage:
  python scripts/repair_doc_store_keys.py --dry-run
  python scripts/repair_doc_store_keys.py
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from config import DOWNLOADED_DOCS_DIR, DOWNLOADED_DOCS_INDEX_PATH
from ingestion.doc_store import DocStore
from rag.urls import canonical_public_url


def _quality(rec: dict) -> tuple[int, int]:
    matched = 1 if rec.get("extracted_hash") == rec.get("content_hash") else 0
    return (matched, len(rec.get("chunk_ids") or []))


def rekey(store: DocStore) -> tuple[dict, int, int]:
    new_docs: dict = {}
    rekeyed = 0
    collisions = 0
    for old_key, rec in store._docs.items():
        canon = canonical_public_url(rec.get("url") or old_key) or old_key
        rec = dict(rec)
        rec["url"] = canon
        if canon != old_key:
            rekeyed += 1
        if canon in new_docs:
            collisions += 1
            if _quality(rec) > _quality(new_docs[canon]):
                new_docs[canon] = rec
        else:
            new_docs[canon] = rec
    return new_docs, rekeyed, collisions


def main() -> int:
    p = argparse.ArgumentParser(description="Re-key DocStore entries to canonical URLs")
    p.add_argument("--dry-run", action="store_true")
    args = p.parse_args()

    store = DocStore(DOWNLOADED_DOCS_INDEX_PATH, DOWNLOADED_DOCS_DIR)
    new_docs, rekeyed, collisions = rekey(store)
    if not args.dry_run:
        store._docs = new_docs
        store.save()
    print(
        f"{'DRY-RUN ' if args.dry_run else ''}rekeyed {rekeyed} of {len(new_docs)} "
        f"doc entries (collisions_resolved={collisions})"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
