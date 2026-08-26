#!/usr/bin/env python3
"""Re-scrape Organization, Careers, and Policies JS tables, then re-embed those pages."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv
from playwright.sync_api import sync_playwright

from config import SCRAPED_PAGES_PATH, USER_AGENT
from ingestion.chunker import chunk_units
from ingestion.crawler import _scrape_rendered_page, launch_chromium
from ingestion.sqlite_kb import upsert_source
from ingestion.store import PageStore
from rag.urls import canonical_public_url

PAGES = (
    "https://www.ncgtc.in/en/Organization",
    "https://www.ncgtc.in/en/Careers",
    "https://www.ncgtc.in/en/Policies",
    "https://www.ncgtc.in/en/ISMS-Policies",
)


def _embed_page(store: PageStore, url: str, title: str, content: str) -> int:
    result = store.upsert_page(url=url, title=title, content=content)
    unit = {
        "source_url": url,
        "title": title,
        "source_type": "html_page",
        "scraped_at": result["record"].get("scraped_at") or "",
        "content": content,
        "content_hash": result["record"].get("content_hash") or "",
        "scope": "global",
    }
    chunks = chunk_units([unit])
    if not chunks:
        return 0
    ids = [str(c.metadata.get("chunk_id")) for c in chunks]
    n = upsert_source(chunks, ids, source_url=url, refresh_index=False)
    store.mark_embedded(url, ids)
    return n


def main() -> int:
    load_dotenv(ROOT / ".env")
    store = PageStore(SCRAPED_PAGES_PATH)
    scraped: list[tuple[str, str, str]] = []
    with sync_playwright() as p:
        browser = launch_chromium(p, headless=True)
        context = browser.new_context(user_agent=USER_AGENT, locale="en-IN")
        page = context.new_page()
        page.set_default_timeout(45_000)
        for raw in PAGES:
            url = canonical_public_url(raw)
            print("FETCH", url)
            page.goto(url, wait_until="domcontentloaded")
            title, content, _html = _scrape_rendered_page(page, url)
            if "/organization" in url.lower():
                facts = (ROOT / "data/curated/ncgtc_organization_facts.txt").read_text(
                    encoding="utf-8"
                ).strip()
                content = facts + "\n\n" + content
            print(f"  title={title!r} chars={len(content)}")
            print(content[:500].replace("\n", " | "))
            scraped.append((url, title or url.rsplit("/", 1)[-1], content))
        browser.close()

    total = 0
    for url, title, content in scraped:
        total += _embed_page(store, url, title, content)
    store.save()

    from ingestion.sqlite_kb import warm_index

    warm_index()
    print(f"Embedded {total} chunks across {len(scraped)} pages")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
