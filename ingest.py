#!/usr/bin/env python3
"""
NCGTC Module 1 — Web scraping & knowledge-base ingestion CLI.

Usage:
  python ingest.py --scrape-only     # Steps 1-3: scrape + extract + chunk (Checkpoint A)
  python ingest.py --embed-only      # Steps 4-5: embed + blue-green store
  python ingest.py                   # full pipeline (scrape then embed)
  python ingest.py --recrawl         # force re-scrape, then embed
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from config import (  # noqa: E402
    CHROMA_DIR,
    COLLECTION_NAME,
    DATA_DIR,
    DOWNLOADED_DOCS_DIR,
    DOWNLOADED_DOCS_INDEX_PATH,
    SCRAPED_PAGES_PATH,
)
from ingestion.chunker import chunk_units  # noqa: E402
from ingestion.crawler import crawl_site  # noqa: E402
from ingestion.doc_extract import extract_all_units  # noqa: E402
from ingestion.doc_store import DocStore  # noqa: E402
from ingestion.embedder import (  # noqa: E402
    collection_count,
    embed_units,
    require_openai_api_key,
)
from ingestion.logging_config import setup_logging  # noqa: E402
from ingestion.store import PageStore  # noqa: E402


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Ingest ncgtc.in (pages + linked docs) into a local Chroma knowledge base.",
    )
    parser.add_argument(
        "--recrawl",
        action="store_true",
        help="Force a full re-scrape of all discovered pages/docs (ignores content cache).",
    )
    parser.add_argument(
        "--embed-only",
        action="store_true",
        help="Skip crawling; extract+chunk+embed from existing caches.",
    )
    parser.add_argument(
        "--scrape-only",
        action="store_true",
        help="Steps 1-3 only: crawl, extract, chunk — report QA summary and stop (no OpenAI spend).",
    )
    parser.add_argument(
        "--log-file",
        type=Path,
        default=DATA_DIR / "ingest.log",
        help="Optional log file path (default: data/ingest.log).",
    )
    return parser.parse_args()


def _quality_report(
    *,
    pages_found: int,
    docs_found: int,
    units: list,
    chunks: list,
    flagged: list,
) -> dict:
    by_type: dict[str, int] = {}
    for u in units:
        st = str(u.get("source_type") or "unknown")
        by_type[st] = by_type.get(st, 0) + 1
    return {
        "pages_found": pages_found,
        "docs_found": docs_found,
        "units_extracted": len(units),
        "units_by_source_type": by_type,
        "chunks_generated": len(chunks),
        "flagged_short_count": len(flagged),
        "flagged_short": flagged[:50],  # cap report size
    }


def main() -> int:
    args = parse_args()
    if args.scrape_only and args.embed_only:
        print("Cannot combine --scrape-only and --embed-only", file=sys.stderr)
        return 2

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    logger = setup_logging(log_file=args.log_file)

    env_path = ROOT / ".env"
    load_dotenv(env_path)
    logger.info("Loaded environment from %s (exists=%s)", env_path, env_path.exists())

    page_store = PageStore(SCRAPED_PAGES_PATH)
    doc_store = DocStore(DOWNLOADED_DOCS_INDEX_PATH, DOWNLOADED_DOCS_DIR)

    crawl_pages_found = len(page_store.urls())
    crawl_docs_found = len(doc_store.urls())

    if not args.embed_only:
        logger.info("=== Crawl phase (recrawl=%s) ===", args.recrawl)
        crawl_stats = crawl_site(page_store, doc_store, recrawl=args.recrawl)
        page_store.save()
        doc_store.save()
        crawl_pages_found = crawl_stats.pages_found
        crawl_docs_found = crawl_stats.docs_found
        logger.info(
            "Crawl stats: pages_found=%d scraped=%d cached=%d skipped=%d errors=%d "
            "docs_found=%d docs_downloaded=%d docs_cached=%d docs_errors=%d",
            crawl_stats.pages_found,
            crawl_stats.pages_scraped,
            crawl_stats.pages_cached,
            crawl_stats.pages_skipped,
            crawl_stats.errors,
            crawl_stats.docs_found,
            crawl_stats.docs_downloaded,
            crawl_stats.docs_cached,
            crawl_stats.docs_errors,
        )
    else:
        logger.info("=== Embed-only / extract-from-cache mode — skipping crawl ===")

    logger.info("=== Extract phase ===")
    units, flagged = extract_all_units(page_store.all_pages(), doc_store.all_docs())
    logger.info("=== Chunk phase ===")
    chunks = chunk_units(units)

    report = _quality_report(
        pages_found=crawl_pages_found,
        docs_found=crawl_docs_found,
        units=units,
        chunks=chunks,
        flagged=flagged,
    )
    report_path = DATA_DIR / "extraction_quality_report.json"
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    logger.info("Extraction quality report written to %s", report_path)
    logger.info(
        "CHECKPOINT A — pages_found=%d docs_found=%d units=%d chunks=%d flagged_short=%d",
        report["pages_found"],
        report["docs_found"],
        report["units_extracted"],
        report["chunks_generated"],
        report["flagged_short_count"],
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))

    if args.scrape_only:
        logger.info("Stopping after Steps 1-3 (--scrape-only). Run without it (or --embed-only) for Steps 4-5.")
        return 0

    logger.info("=== Embed + store phase (blue-green) ===")
    try:
        require_openai_api_key()
    except Exception as exc:
        logger.error("%s", exc)
        logger.error(
            "Caches are saved. Add OPENAI_API_KEY to .env, then run: "
            "python ingest.py --embed-only"
        )
        return 1

    embed_stats = embed_units(units, page_store=page_store, doc_store=doc_store)
    page_store.save()
    doc_store.save()

    count = collection_count()
    logger.info(
        "DONE collection=%s chroma_dir=%s vectors=%s chunks_created=%d "
        "chunks_embedded=%d embedding_errors=%d cached_pages=%d cached_docs=%d",
        COLLECTION_NAME,
        CHROMA_DIR,
        count,
        embed_stats["chunks_created"],
        embed_stats["chunks_embedded"],
        embed_stats["embedding_errors"],
        len(page_store.urls()),
        len(doc_store.urls()),
    )

    if embed_stats["embedding_errors"] > 0:
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
