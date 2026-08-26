#!/usr/bin/env python3
"""Upsert a curated text/markdown page into the website knowledge base.

Usage:
  python scripts/ingest_curated_kb.py data/curated/ncgtc_revenue_financial_overview.txt \\
      --title "NCGTC Revenue and Financial Overview" \\
      --url "https://www.ncgtc.in/en/curated/revenue-financial-overview"
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv

from config import SCRAPED_PAGES_PATH
from ingestion.chunker import chunk_units
from ingestion.sqlite_kb import upsert_source
from ingestion.store import PageStore


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Ingest one curated page into knowledge_vectors.db")
    p.add_argument("path", type=Path, help="Path to .txt/.md content file")
    p.add_argument("--title", required=True, help="Page title shown as source")
    p.add_argument(
        "--url",
        required=True,
        help="Canonical source URL key (use a curated ncgtc.in path)",
    )
    return p.parse_args()


def main() -> int:
    args = parse_args()
    load_dotenv(ROOT / ".env")

    path = args.path
    if not path.is_file():
        print(f"File not found: {path}", file=sys.stderr)
        return 1

    content = path.read_text(encoding="utf-8").strip()
    if not content:
        print("Content file is empty", file=sys.stderr)
        return 1

    store = PageStore(SCRAPED_PAGES_PATH)
    result = store.upsert_page(url=args.url, title=args.title, content=content)
    store.save()
    print(
        f"PageStore upsert url={args.url} changed={result['changed']} "
        f"is_new={result['is_new']}"
    )

    unit = {
        "source_url": args.url,
        "title": args.title,
        "source_type": "curated_page",
        "scraped_at": result["record"].get("scraped_at") or "",
        "content": content,
        "content_hash": result["record"].get("content_hash") or "",
        "scope": "global",
    }
    chunks = chunk_units([unit])
    if not chunks:
        print("Chunking produced zero chunks", file=sys.stderr)
        return 2

    ids = [str(c.metadata.get("chunk_id")) for c in chunks]
    n = upsert_source(chunks, ids, source_url=args.url)
    store.mark_embedded(args.url, ids)
    store.save()
    print(f"Embedded {n} chunk(s) into knowledge_vectors.db for {args.title}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
