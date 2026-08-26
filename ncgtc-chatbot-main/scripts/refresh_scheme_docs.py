#!/usr/bin/env python3
"""Re-scrape product-details + policy child pages, attach parent/scheme on PDFs, re-index."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv
from playwright.sync_api import sync_playwright

from config import (
    DOWNLOADED_DOCS_DIR,
    DOWNLOADED_DOCS_INDEX_PATH,
    SCRAPED_PAGES_PATH,
    USER_AGENT,
)
from ingestion.chunker import chunk_units
from ingestion.crawler import (
    _extract_doc_links,
    _merge_discovered_doc,
    _scrape_rendered_page,
    clear_noise_doc_parents,
    download_documents,
    launch_chromium,
    RobotsGuard,
)
from ingestion.doc_store import DocStore
from ingestion.sqlite_kb import patch_doc_hierarchy, upsert_source, warm_index
from ingestion.store import PageStore
from rag.urls import canonical_public_url, scheme_code_from_url

DEFAULT_NEEDLES = (
    "/product-details/",
    "/isms",
    "/right-information",
    "/corporate-social",
    "/policies",
)


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Refresh scheme/MLI/policy PDF capture")
    p.add_argument(
        "--contains",
        action="append",
        default=[],
        help="Only visit cached URLs containing this substring (repeatable). "
        "Default: product-details + ISMS/CSR/RTI/Policies.",
    )
    p.add_argument("--limit", type=int, default=None, help="Max HTML pages to re-scrape")
    p.add_argument("--embed", action="store_true", help="Re-embed updated HTML pages and new PDFs")
    return p.parse_args()


def _target_urls(store: PageStore, needles: tuple[str, ...], limit: int | None) -> list[str]:
    out: list[str] = []
    for url in store.urls():
        low = url.lower()
        if any(n.lower() in low for n in needles):
            out.append(url)
    out.sort()
    if limit is not None:
        return out[: max(0, int(limit))]
    return out


def _embed_html_page(store: PageStore, url: str, title: str, content: str) -> int:
    result = store.upsert_page(url=url, title=title, content=content)
    scheme_code = scheme_code_from_url(url)
    unit = {
        "source_url": url,
        "title": title,
        "source_type": "html_page",
        "scraped_at": result["record"].get("scraped_at") or "",
        "content": content,
        "content_hash": result["record"].get("content_hash") or "",
        "scope": "global",
        "parent_url": url if scheme_code else "",
        "scheme_code": scheme_code,
    }
    chunks = chunk_units([unit])
    if not chunks:
        return 0
    ids = [str(c.metadata.get("chunk_id")) for c in chunks]
    n = upsert_source(chunks, ids, source_url=url, refresh_index=False)
    store.mark_embedded(url, ids)
    return n


def main() -> int:
    args = parse_args()
    load_dotenv(ROOT / ".env")
    needles = tuple(args.contains) if args.contains else DEFAULT_NEEDLES
    page_store = PageStore(SCRAPED_PAGES_PATH)
    doc_store = DocStore(DOWNLOADED_DOCS_INDEX_PATH, DOWNLOADED_DOCS_DIR)
    targets = _target_urls(page_store, needles, args.limit)
    if not targets:
        print("No matching cached pages. Run a crawl first.")
        return 1

    discovered: dict[str, dict[str, str]] = {}
    scraped: list[tuple[str, str, str]] = []
    with sync_playwright() as p:
        browser = launch_chromium(p, headless=True)
        context = browser.new_context(user_agent=USER_AGENT, locale="en-IN")
        page = context.new_page()
        page.set_default_timeout(45_000)
        for url in targets:
            print("FETCH", url)
            try:
                page.goto(url, wait_until="domcontentloaded")
                title, content, _html = _scrape_rendered_page(page, url)
            except Exception as exc:
                print(f"  FAIL {exc}")
                continue
            pdfs = [u for u, _t in _extract_doc_links(page, url)]
            print(
                f"  title={title!r} chars={len(content)} pdfs={len(pdfs)} "
                f"has_pdf_text={'.pdf' in content.lower()}"
            )
            for doc_url, link_title in _extract_doc_links(page, url):
                _merge_discovered_doc(
                    discovered, doc_url, parent_url=url, title=link_title
                )
            scraped.append((url, title or url.rsplit("/", 1)[-1], content))
        browser.close()

    robots = RobotsGuard()
    doc_stats = download_documents(discovered, doc_store, robots, recrawl=False)
    cleared = clear_noise_doc_parents(doc_store)
    page_store.save()
    for url, title, content in scraped:
        page_store.upsert_page(url=url, title=title, content=content)
    page_store.save()
    doc_store.save()

    summary = {
        "pages_scraped": len(scraped),
        "docs_discovered": len(discovered),
        "docs_downloaded": doc_stats.docs_downloaded,
        "docs_cached": doc_stats.docs_cached,
        "docs_errors": doc_stats.docs_errors,
        "noise_parents_cleared": cleared,
        "parents_with_scheme": sum(
            1
            for meta in discovered.values()
            if scheme_code_from_url("", parent_url=meta.get("parent_url") or "")
        ),
    }
    print(json.dumps(summary, indent=2))

    patched = patch_doc_hierarchy(doc_store.all_docs())
    print(f"Patched KB metadata rows={patched}")

    if not args.embed:
        print("Skipping embed. Re-run with --embed to index updated pages/PDFs.")
        return 0

    total = 0
    for url, title, content in scraped:
        total += _embed_html_page(page_store, url, title, content)
    page_store.save()

    from ingestion.embedder import embed_missing_linked_docs

    missing = embed_missing_linked_docs(
        url_contains=("/content/products/", "/pdf/policies/", "/isms")
    )
    warm_index()
    print(f"Embedded html_chunks={total} missing_docs={json.dumps(missing)}")
    return 0 if doc_stats.docs_errors == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
