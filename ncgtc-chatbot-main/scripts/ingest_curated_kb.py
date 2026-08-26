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

# High-priority scheme anchors. Re-run: python scripts/ingest_curated_kb.py --all
SCHEME_CURATED: tuple[tuple[str, str, str], ...] = (
    (
        "data/curated/eclgs_5_0_facts.txt",
        "ECLGS 5.0 Operational Facts",
        "https://www.ncgtc.in/en/curated/eclgs-5-0-facts",
    ),
    (
        "data/curated/eclgs_covid_vs_5_0.txt",
        "ECLGS 5.0 vs COVID-era ECLGS",
        "https://www.ncgtc.in/en/curated/eclgs-covid-vs-5-0",
    ),
    (
        "data/curated/cgss_facts.txt",
        "CGSS Start-ups Guarantee Cover Facts",
        "https://www.ncgtc.in/en/curated/cgss-facts",
    ),
    (
        "data/curated/cgfsi_standup_india_slabs.txt",
        "CGFSI Stand-Up India Guarantee Slabs",
        "https://www.ncgtc.in/en/curated/cgfsi-slabs",
    ),
    (
        "data/curated/cgfmu_portfolio_facts.txt",
        "CGFMU Portfolio Guarantee Facts",
        "https://www.ncgtc.in/en/curated/cgfmu-portfolio",
    ),
    (
        "data/curated/ncgtc_trustee_role.txt",
        "NCGTC Trustee Role",
        "https://www.ncgtc.in/en/curated/trustee-role",
    ),
    (
        "data/curated/ncgtc_all_schemes_overview.txt",
        "NCGTC Schemes Overview",
        "https://www.ncgtc.in/en/curated/all-schemes-overview",
    ),
    (
        "data/curated/cgtmse_not_ncgtc.txt",
        "CGTMSE is not an NCGTC scheme",
        "https://www.ncgtc.in/en/curated/cgtmse-not-ncgtc",
    ),
)


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Ingest one curated page into knowledge_vectors.db")
    p.add_argument("path", type=Path, nargs="?", help="Path to .txt/.md content file")
    p.add_argument("--title", help="Page title shown as source")
    p.add_argument(
        "--url",
        help="Canonical source URL key (use a curated ncgtc.in path)",
    )
    p.add_argument(
        "--all",
        action="store_true",
        help="Ingest scheme curated files (ECLGS 5.0, CGSS, CGFSI, CGFMU, trustee, all-schemes overview)",
    )
    return p.parse_args()


def ingest_one(path: Path, title: str, url: str) -> int:
    if not path.is_file():
        print(f"File not found: {path}", file=sys.stderr)
        return 1

    content = path.read_text(encoding="utf-8").strip()
    if not content:
        print("Content file is empty", file=sys.stderr)
        return 1

    store = PageStore(SCRAPED_PAGES_PATH)
    result = store.upsert_page(url=url, title=title, content=content)
    store.save()
    print(
        f"PageStore upsert url={url} changed={result['changed']} "
        f"is_new={result['is_new']}"
    )

    unit = {
        "source_url": url,
        "title": title,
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
    n = upsert_source(chunks, ids, source_url=url)
    store.mark_embedded(url, ids)
    store.save()
    print(f"Embedded {n} chunk(s) into knowledge_vectors.db for {title}")
    return 0


def main() -> int:
    args = parse_args()
    load_dotenv(ROOT / ".env")

    if args.all:
        code = 0
        for rel, title, url in SCHEME_CURATED:
            print(f"--- {title} ---")
            rc = ingest_one(ROOT / rel, title, url)
            if rc != 0:
                code = rc
        return code

    if not args.path or not args.title or not args.url:
        print("Provide path --title --url, or use --all", file=sys.stderr)
        return 2
    return ingest_one(args.path, args.title, args.url)


if __name__ == "__main__":
    raise SystemExit(main())
