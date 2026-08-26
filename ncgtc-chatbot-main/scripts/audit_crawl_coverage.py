#!/usr/bin/env python3
"""Coverage audit: product-page downloadables vs downloaded_docs_index + KB.

Offline (default): extract PDF/DOCX/DOC URLs already stored on crawled product
pages and compare to the document index / knowledge_vectors.db.

Live (--live): re-open each product-details page, click document surfaces, and
enumerate hrefs from the rendered page.

Writes data/crawl_coverage.json for the document-enumeration honesty note.

Usage:
  python scripts/audit_crawl_coverage.py
  python scripts/audit_crawl_coverage.py --live
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv

from config import (
    DATA_DIR,
    DOWNLOADED_DOCS_DIR,
    DOWNLOADED_DOCS_INDEX_PATH,
    SCRAPED_PAGES_PATH,
    USER_AGENT,
)
from ingestion.doc_store import DocStore
from ingestion.sqlite_kb import SQLITE_KB_PATH, count as kb_count, warm_index
from ingestion.store import PageStore
from rag.urls import canonical_public_url

_DOC_URL_RE = re.compile(
    r"https?://(?:www\.)?ncgtc\.in/[^\s\"'<>]+?\.(?:pdf|docx?|PDF|DOCX?)",
    re.I,
)
_PRODUCT_RE = re.compile(r"/product-details/([^/]+)/", re.I)
_OUT = DATA_DIR / "crawl_coverage.json"


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Audit scheme document coverage")
    p.add_argument(
        "--live",
        action="store_true",
        help="Re-render each product page with Playwright (slow, network)",
    )
    return p.parse_args()


def _is_doc_url(url: str) -> bool:
    path = (urlparse(url).path or "").lower()
    return path.endswith((".pdf", ".docx", ".doc"))


def _kb_urls() -> set[str]:
    urls: set[str] = set()
    if not SQLITE_KB_PATH.exists():
        return urls
    try:
        warm_index()
        from ingestion.sqlite_kb import _INDEX, _index_lock

        with _index_lock:
            index = _INDEX
        if not index:
            return urls
        for meta in index["metas"]:
            url = canonical_public_url(str(meta.get("source_url") or meta.get("url") or ""))
            if url:
                urls.add(url)
    except Exception:
        pass
    return urls


def _docs_from_text(text: str) -> list[str]:
    found: list[str] = []
    for match in _DOC_URL_RE.findall(text or ""):
        url = canonical_public_url(match.rstrip(".,);"))
        if _is_doc_url(url):
            found.append(url)
    return list(dict.fromkeys(found))


def _live_docs(product_urls: list[str]) -> dict[str, list[dict[str, str]]]:
    from playwright.sync_api import sync_playwright

    from ingestion.crawler import (
        _extract_doc_links,
        _enrich_product_documents,
        launch_chromium,
        _wait_for_content,
    )

    out: dict[str, list[dict[str, str]]] = {u: [] for u in product_urls}
    with sync_playwright() as p:
        browser = launch_chromium(p, headless=True)
        context = browser.new_context(user_agent=USER_AGENT, locale="en-IN")
        page = context.new_page()
        try:
            for url in product_urls:
                try:
                    page.goto(url, wait_until="domcontentloaded")
                    _wait_for_content(page)
                    _enrich_product_documents(page, url)
                    rows = _extract_doc_links(page, url)
                    out[url] = [{"title": t, "url": d} for d, t in rows]
                    print(f"LIVE {url} docs={len(out[url])}")
                except Exception as exc:
                    print(f"LIVE FAIL {url}: {exc}", file=sys.stderr)
        finally:
            context.close()
            browser.close()
    return out


def main() -> int:
    load_dotenv(ROOT / ".env")
    args = parse_args()
    pages = PageStore(SCRAPED_PAGES_PATH)
    doc_store = DocStore(DOWNLOADED_DOCS_INDEX_PATH, DOWNLOADED_DOCS_DIR)
    kb_urls = _kb_urls()

    products: dict[str, dict] = {}
    product_urls: list[str] = []
    for url in pages.urls():
        match = _PRODUCT_RE.search(url)
        if not match:
            continue
        code = match.group(1).upper()
        rec = pages.get(url) or {}
        product_urls.append(url)
        on_page = _docs_from_text(str(rec.get("content") or ""))
        products[code] = {
            "product_url": url,
            "on_site": [{"url": u} for u in on_page],
            "in_kb": [],
            "missing_from_kb": [],
            "not_embedded": [],
        }

    live: dict[str, list[dict[str, str]]] = {}
    if args.live:
        live = _live_docs(product_urls)
        for url, rows in live.items():
            match = _PRODUCT_RE.search(url)
            if not match:
                continue
            code = match.group(1).upper()
            if code not in products:
                continue
            seen = {canonical_public_url(str(x.get("url") or "")) for x in products[code]["on_site"]}
            for row in rows:
                u = canonical_public_url(str(row.get("url") or ""))
                if u and u not in seen:
                    products[code]["on_site"].append(row)
                    seen.add(u)

    store_by_url = {
        canonical_public_url(str(r.get("url") or "")): r for r in doc_store.all_docs()
    }

    for code, rec in products.items():
        site_urls = [
            canonical_public_url(str(item.get("url") or ""))
            for item in rec["on_site"]
        ]
        site_urls = [u for u in site_urls if u]
        # Also count index docs tagged with this scheme even if not in page text.
        for url, doc in store_by_url.items():
            tagged = str(doc.get("scheme_code") or "").upper() == code
            parent = str(doc.get("parent_url") or "")
            if tagged or f"/product-details/{code.lower()}/" in parent.lower():
                if url not in site_urls:
                    rec["on_site"].append(
                        {"url": url, "title": doc.get("title") or ""}
                    )
                    site_urls.append(url)

        for url in dict.fromkeys(site_urls):
            doc = store_by_url.get(url)
            in_kb = url in kb_urls
            embedded = bool(doc) and doc.get("extracted_hash") == doc.get("content_hash") and bool(
                doc.get("extracted_hash")
            )
            item = {
                "url": url,
                "title": (doc or {}).get("title") or "",
                "embedded": embedded,
                "in_kb": in_kb,
            }
            if in_kb and embedded:
                rec["in_kb"].append(item)
            else:
                rec["missing_from_kb"].append(item)
                if doc and not embedded:
                    rec["not_embedded"].append(item)

    payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "kb_chunk_count": kb_count(),
        "doc_store_count": len(doc_store.all_docs()),
        "live": bool(args.live),
        "products": products,
    }
    _OUT.parent.mkdir(parents=True, exist_ok=True)
    _OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"Wrote {_OUT}")
    for code, rec in sorted(products.items()):
        print(
            f"{code:12} on_site={len(rec['on_site']):3} "
            f"in_kb={len(rec['in_kb']):3} missing={len(rec['missing_from_kb']):3} "
            f"not_embedded={len(rec['not_embedded']):3}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
