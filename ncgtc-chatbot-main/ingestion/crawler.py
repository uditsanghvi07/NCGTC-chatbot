"""Playwright-based crawler for ncgtc.in (JS-rendered Angular site)."""

from __future__ import annotations

import hashlib
import logging
import re
import time
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urldefrag, urljoin, urlparse, urlunparse
from urllib import robotparser

import requests
from playwright.sync_api import Browser, Page, sync_playwright

from config import (
    ALLOWED_DOMAINS,
    DOC_EXTENSIONS,
    MAX_CRAWL_DEPTH,
    MIN_CONTENT_CHARS,
    NAV_WAIT_MS,
    REQUEST_TIMEOUT_MS,
    ROOT_URL,
    SKIP_EXTENSIONS,
    SKIP_PATH_PREFIXES,
    USER_AGENT,
)
from ingestion.cleaner import (
    content_fingerprint,
    extract_main_content,
    extract_title,
    is_near_duplicate,
)
from rag.urls import canonical_public_url, citation_title, scheme_code_from_url

logger = logging.getLogger("ncgtc.ingest.crawler")

_HYDRATE_PATHS = (
    "/product-details/",
    "/policies",
    "/isms",
    "/right-information",
    "/corporate-social",
    "/publications",
    "/circulars",
    "/careers",
)
_NOISE_DOC_PATHS = (
    "/pdf/west/",
    "/pdf/south/",
    "/pdf/east/",
    "/pdf/northeast/",
    "/pdf/north/",
)
_IMPACT_ASSESSMENT_RE = re.compile(
    r"(?is)\n*Impact Assessment Reports\b.*?(?=\n(?:Documents:|Registered MLIs:)|\Z)"
)


def launch_chromium(playwright, *, headless: bool = True) -> Browser:
    """Launch Chromium; fall back to installed Chrome/Edge if Playwright's browser is missing."""
    last: Exception | None = None
    for kwargs in ({}, {"channel": "chrome"}, {"channel": "msedge"}):
        try:
            browser = playwright.chromium.launch(headless=headless, **kwargs)
            logger.info("Launched browser via %s", kwargs or "playwright chromium")
            return browser
        except Exception as exc:
            last = exc
            logger.warning("Browser launch failed (%s): %s", kwargs or "bundled", exc)
    raise RuntimeError("Could not launch Chromium, Chrome, or Edge") from last


@dataclass
class CrawlStats:
    pages_found: int = 0
    pages_scraped: int = 0
    pages_cached: int = 0
    pages_skipped: int = 0
    errors: int = 0
    docs_found: int = 0
    docs_downloaded: int = 0
    docs_cached: int = 0
    docs_errors: int = 0


def normalize_url(url: str) -> str | None:
    """Normalize and validate an internal ncgtc.in URL."""
    if not url:
        return None
    url = url.strip()
    if url.startswith("//"):
        url = "https:" + url
    if url.startswith("javascript:") or url.startswith("mailto:") or url.startswith("tel:"):
        return None

    absolute = urljoin(ROOT_URL, url)
    absolute, _frag = urldefrag(absolute)
    parsed = urlparse(absolute)

    if parsed.scheme not in {"http", "https"}:
        return None
    host = (parsed.hostname or "").lower()
    if host not in ALLOWED_DOMAINS:
        return None

    path = parsed.path or "/"
    lower_path = path.lower()
    if any(lower_path.startswith(prefix) for prefix in SKIP_PATH_PREFIXES):
        return None
    # Page-navigation only: linked documents are collected separately via
    # _extract_doc_links / sitemap doc seeds — never queued as HTML pages.
    if any(lower_path.endswith(ext) for ext in DOC_EXTENSIONS):
        return None
    if any(lower_path.endswith(ext) for ext in SKIP_EXTENSIONS):
        return None

    # Drop query/fragment noise for cache keys; keep clean path
    cleaned = urlunparse(("https", "www.ncgtc.in", path.rstrip("/") or "/", "", "", ""))
    return cleaned


class RobotsGuard:
    def __init__(self, root_url: str = ROOT_URL) -> None:
        self.rp = robotparser.RobotFileParser()
        robots_url = urljoin(root_url, "/robots.txt")
        self.available = False
        try:
            resp = requests.get(
                robots_url,
                timeout=20,
                headers={"User-Agent": USER_AGENT},
            )
            if resp.status_code == 200:
                self.rp.parse(resp.text.splitlines())
                self.available = True
                logger.info("Loaded robots.txt from %s", robots_url)
            else:
                logger.warning("robots.txt returned HTTP %s — allowing crawl with caution", resp.status_code)
        except Exception:
            logger.exception("Failed to fetch robots.txt from %s — allowing crawl with caution", robots_url)

    def allowed(self, url: str) -> bool:
        if not self.available:
            return True
        return self.rp.can_fetch(USER_AGENT, url) or self.rp.can_fetch("*", url)


def _seed_urls_from_sitemap(robots: RobotsGuard) -> tuple[list[str], set[str]]:
    """
    Optional seed boost from sitemap.xml (still domain + robots constrained).
    Returns (page_seeds, document_urls). Documents are never queued as pages.
    """
    sitemap_url = urljoin(ROOT_URL, "/sitemap.xml")
    seeds: list[str] = []
    docs: set[str] = set()
    try:
        resp = requests.get(sitemap_url, timeout=30, headers={"User-Agent": USER_AGENT})
        if resp.status_code != 200:
            logger.warning("Sitemap fetch failed HTTP %s", resp.status_code)
            return seeds, docs
        for match in re.findall(r"<loc>\s*([^<]+)\s*</loc>", resp.text):
            raw = match.strip()
            absolute = _resolve_same_domain_absolute(raw, ROOT_URL)
            if absolute and _doc_extension_of(absolute):
                if robots.allowed(absolute):
                    docs.add(absolute)
                continue
            norm = normalize_url(raw)
            if norm and robots.allowed(norm):
                seeds.append(norm)
        seeds = list(dict.fromkeys(seeds))
        logger.info(
            "Sitemap contributed %d page seeds and %d document URLs",
            len(seeds),
            len(docs),
        )
    except Exception:
        logger.exception("Failed reading sitemap.xml — continuing with root URL only")
    return seeds, docs


def _extract_links(page: Page, base_url: str) -> list[str]:
    hrefs = page.eval_on_selector_all(
        "a[href]",
        "els => els.map(e => e.href || e.getAttribute('href') || '')",
    )
    links: list[str] = []
    for href in hrefs:
        norm = normalize_url(urljoin(base_url, href))
        if norm:
            links.append(norm)
    return list(dict.fromkeys(links))


def _doc_extension_of(url: str) -> str | None:
    """Return the matched document extension (e.g. '.pdf') if this URL points at one."""
    path = (urlparse(url).path or "").lower()
    for ext in DOC_EXTENSIONS:
        if path.endswith(ext):
            return ext
    return None


def _is_noise_doc_url(url: str) -> bool:
    path = (urlparse(url).path or "").lower().replace("\\", "/")
    return any(part in path for part in _NOISE_DOC_PATHS)


def _is_scheme_linked_doc(url: str) -> bool:
    path = (urlparse(url).path or "").lower().replace("\\", "/")
    return "/content/products/" in path and not _is_noise_doc_url(url)


def clear_noise_doc_parents(doc_store) -> int:
    """Drop scheme parent tags accidentally applied to tourist-guide PDFs."""
    cleared = 0
    for rec in doc_store.all_docs():
        url = str(rec.get("url") or "")
        if not _is_noise_doc_url(url):
            continue
        if rec.get("parent_url") or rec.get("scheme_code"):
            rec["parent_url"] = ""
            rec["scheme_code"] = ""
            cleared += 1
    return cleared


def _resolve_same_domain_absolute(href: str, base_url: str) -> str | None:
    """
    Like normalize_url but does NOT reject document extensions — used only for
    discovering downloadable .pdf/.docx/.doc links, never for page navigation.
    """
    if not href:
        return None
    href = href.strip().replace("\\", "/")
    if href.startswith("javascript:") or href.startswith("mailto:") or href.startswith("tel:"):
        return None
    if href.startswith("//"):
        href = "https:" + href
    absolute = urljoin(base_url, href)
    absolute, _frag = urldefrag(absolute)
    parsed = urlparse(absolute)
    if parsed.scheme not in {"http", "https"}:
        return None
    host = (parsed.hostname or "").lower()
    if host not in ALLOWED_DOMAINS:
        return None
    try:
        from rag.urls import canonical_public_url

        return canonical_public_url(absolute)
    except Exception:
        return absolute


def _looks_hashed_doc_title(title: str) -> bool:
    stem = re.sub(r"\.(pdf|docx?)$", "", (title or "").strip(), flags=re.I)
    return bool(re.fullmatch(r"\d{10,}", stem))


def _merge_discovered_doc(
    store: dict[str, dict[str, str]],
    doc_url: str,
    *,
    parent_url: str = "",
    title: str = "",
) -> None:
    """Keep product-details parents and human link text over sitemap/hashed names."""
    if not doc_url or _is_noise_doc_url(doc_url):
        return
    prev = store.get(doc_url) or {}
    new_parent = (parent_url or "").strip()
    if "/product-details/" in new_parent.lower() and not _is_scheme_linked_doc(doc_url):
        return
    old_parent = (prev.get("parent_url") or "").strip()
    if "/product-details/" in new_parent.lower():
        parent = new_parent
    elif "/product-details/" in old_parent.lower():
        parent = old_parent
    else:
        parent = new_parent or old_parent
    new_title = (title or "").strip()
    old_title = (prev.get("title") or "").strip()
    if new_title and not _looks_hashed_doc_title(new_title):
        chosen_title = new_title
    elif old_title and not _looks_hashed_doc_title(old_title):
        chosen_title = old_title
    else:
        chosen_title = new_title or old_title
    store[doc_url] = {"parent_url": parent, "title": chosen_title}


def _extract_doc_links(page: Page, base_url: str) -> list[tuple[str, str]]:
    """
    Find .pdf/.docx/.doc links on the current rendered page. Returns
    (canonical_url, link_text) pairs. Documents are never queued as HTML pages.
    """
    try:
        rows = page.evaluate(
            """() => Array.from(document.querySelectorAll('a[href]')).map((a) => ({
                href: a.href || a.getAttribute('href') || '',
                title: (a.innerText || a.getAttribute('title') || '').trim(),
            }))"""
        )
    except Exception:
        hrefs = page.eval_on_selector_all(
            "a[href]",
            "els => els.map(e => e.href || e.getAttribute('href') || '')",
        )
        rows = [{"href": h, "title": ""} for h in hrefs]
    docs: list[tuple[str, str]] = []
    seen: set[str] = set()
    for row in rows or []:
        href = str((row or {}).get("href") or "")
        title = str((row or {}).get("title") or "").strip()
        absolute = _resolve_same_domain_absolute(href, base_url)
        if not absolute or not _doc_extension_of(absolute) or absolute in seen:
            continue
        if _is_noise_doc_url(absolute):
            continue
        if "/product-details/" in (base_url or "").lower() and not _is_scheme_linked_doc(absolute):
            continue
        seen.add(absolute)
        docs.append((absolute, title))
    return docs


def _record_page_docs(
    store: dict[str, dict[str, str]],
    page: Page,
    parent_url: str,
) -> None:
    for doc_url, title in _extract_doc_links(page, parent_url):
        _merge_discovered_doc(store, doc_url, parent_url=parent_url, title=title)


def download_documents(
    doc_urls: set[str] | dict[str, dict[str, str]],
    doc_store,
    robots: "RobotsGuard",
    *,
    recrawl: bool = False,
    max_bytes: int = 25 * 1024 * 1024,
) -> CrawlStats:
    """
    Download newly-discovered (or changed, if recrawl) .pdf/.docx/.doc files to
    DOWNLOADED_DOCS_DIR, keyed/cached by URL so re-runs skip unchanged files.

    Files larger than `max_bytes` (default 25MB) are skipped — multi-hundred-MB
    annual reports blow up wall-clock and embedding cost without improving
    chat grounding for scheme Q&A.

    `doc_urls` may be a set of URLs or URL -> {parent_url, title} from the page
    that linked the file.
    """
    stats = CrawlStats()
    if isinstance(doc_urls, dict):
        items: list[tuple[str, dict[str, str]]] = [
            (canonical_public_url(url), dict(meta or {})) for url, meta in doc_urls.items()
        ]
    else:
        items = [(canonical_public_url(url), {}) for url in doc_urls]

    for url, extra in sorted(items, key=lambda item: item[0]):
        if not url:
            continue
        stats.docs_found += 1
        ext = _doc_extension_of(url)
        if not ext:
            continue
        if not robots.allowed(url):
            logger.info("SKIP doc robots.txt disallows %s", url)
            continue

        parent_url = canonical_public_url(str(extra.get("parent_url") or "")) or str(
            extra.get("parent_url") or ""
        )
        scheme_code = scheme_code_from_url(url, parent_url=parent_url)
        link_title = str(extra.get("title") or "").strip()
        fallback_title = citation_title(urlparse(url).path.rsplit("/", 1)[-1] or url, url)
        title = (
            citation_title(link_title, url)
            if link_title and not _looks_hashed_doc_title(link_title)
            else fallback_title
        )

        cached = doc_store.get(url)
        local_path = doc_store.local_path_for(url, ext)
        # Recover from on-disk files even if the JSON index was never saved
        # (e.g. process killed mid-download).
        if not recrawl and local_path.is_file() and local_path.stat().st_size > 0:
            raw = local_path.read_bytes()
            content_hash = hashlib.sha256(raw).hexdigest()
            existing_title = str((cached or {}).get("title") or "")
            if existing_title and not _looks_hashed_doc_title(existing_title) and _looks_hashed_doc_title(
                title
            ):
                title = existing_title
            doc_store.upsert_doc(
                url=url,
                title=title,
                local_path=local_path,
                content_hash=content_hash,
                doc_type=ext.lstrip("."),
                parent_url=parent_url or (cached or {}).get("parent_url") or "",
                scheme_code=scheme_code or (cached or {}).get("scheme_code") or "",
            )
            stats.docs_cached += 1
            logger.info("DOC DISK CACHE hit url=%s bytes=%d parent=%s", url, len(raw), parent_url or "-")
            continue
        if cached and not recrawl:
            local = Path(cached.get("local_path") or "")
            if local.is_file():
                stats.docs_cached += 1
                content_hash = cached.get("content_hash") or hashlib.sha256(
                    local.read_bytes()
                ).hexdigest()
                existing_title = str(cached.get("title") or "")
                if existing_title and not _looks_hashed_doc_title(existing_title) and (
                    not title or _looks_hashed_doc_title(title)
                ):
                    title = existing_title
                doc_store.upsert_doc(
                    url=url,
                    title=title or cached.get("title") or url,
                    local_path=local,
                    content_hash=content_hash,
                    doc_type=ext.lstrip("."),
                    downloaded_at=cached.get("downloaded_at"),
                    parent_url=parent_url or cached.get("parent_url") or "",
                    scheme_code=scheme_code or cached.get("scheme_code") or "",
                )
                logger.info("DOC CACHE hit url=%s parent=%s", url, parent_url or "-")
                continue

        try:
            resp = requests.get(
                url,
                timeout=90,
                headers={"User-Agent": USER_AGENT},
                stream=True,
            )
            resp.raise_for_status()
            # Honour Content-Length when present to skip giants early.
            cl = resp.headers.get("Content-Length")
            if cl and int(cl) > max_bytes:
                stats.docs_errors += 1
                logger.warning(
                    "SKIP oversized document Content-Length=%s max=%s url=%s",
                    cl,
                    max_bytes,
                    url,
                )
                resp.close()
                continue

            local_path = doc_store.local_path_for(url, ext)
            local_path.parent.mkdir(parents=True, exist_ok=True)
            hasher = hashlib.sha256()
            total = 0
            with local_path.open("wb") as fh:
                for chunk in resp.iter_content(chunk_size=1024 * 256):
                    if not chunk:
                        continue
                    total += len(chunk)
                    if total > max_bytes:
                        fh.close()
                        local_path.unlink(missing_ok=True)
                        raise ValueError(
                            f"download exceeded max_bytes={max_bytes} (got >{total})"
                        )
                    hasher.update(chunk)
                    fh.write(chunk)
            content_hash = hasher.hexdigest()
        except Exception as exc:
            stats.docs_errors += 1
            logger.warning("Failed downloading document %s: %s", url, exc)
            continue

        if total == 0:
            stats.docs_errors += 1
            logger.warning("SKIP empty document download %s", url)
            local_path.unlink(missing_ok=True)
            continue

        result = doc_store.upsert_doc(
            url=url,
            title=title,
            local_path=local_path,
            content_hash=content_hash,
            doc_type=ext.lstrip("."),
            parent_url=parent_url or (cached or {}).get("parent_url") or "",
            scheme_code=scheme_code or (cached or {}).get("scheme_code") or "",
        )
        stats.docs_downloaded += 1
        logger.info(
            "DOC %s url=%s bytes=%d changed=%s parent=%s scheme=%s",
            "NEW" if result["is_new"] else "UPD",
            url,
            total,
            result["changed"],
            parent_url or "-",
            scheme_code or "-",
        )
        time.sleep(0.15)

    logger.info(
        "Document download complete found=%d downloaded=%d cached=%d errors=%d",
        stats.docs_found,
        stats.docs_downloaded,
        stats.docs_cached,
        stats.docs_errors,
    )
    return stats


def _wait_for_content(page: Page) -> None:
    """Give Angular time to hydrate; best-effort, never silent-fail forever."""
    try:
        page.wait_for_load_state("networkidle", timeout=REQUEST_TIMEOUT_MS)
    except Exception:
        logger.debug("networkidle wait timed out — continuing with DOM content")
    page.wait_for_timeout(NAV_WAIT_MS)
    # Prefer main content region when present
    try:
        page.wait_for_selector("main, #ProductContent, h1, article", timeout=8_000)
    except Exception:
        logger.debug("Primary content selector not found — using full rendered HTML")


def _enrich_careers_tables(page: Page, url: str) -> str:
    """Open the Past Recruitments tab and return visible table text.

    Angular hides that table until the tab is clicked. HTML extract alone
    often captured the empty current-openings placeholder.
    """
    if "/careers" not in (url or "").lower():
        return ""
    extra = ""
    try:
        tab = page.get_by_role("tab", name=re.compile(r"past\s+recruitments", re.I))
        if tab.count() == 0:
            tab = page.get_by_text(re.compile(r"past\s+recruitments", re.I))
        if tab.count() == 0:
            return ""
        tab.first.click()
        page.wait_for_timeout(1500)
        try:
            page.wait_for_selector("table tbody tr td", timeout=10_000)
        except Exception:
            logger.debug("Careers table rows did not appear after clicking Past Recruitments")
        extra = page.evaluate(
            """() => {
                const bits = [];
                document.querySelectorAll('table').forEach((t) => {
                    const text = (t.innerText || '').trim();
                    if (text) bits.push('TABLE:\\n' + text);
                });
                return bits.join('\\n\\n');
            }"""
        )
        logger.info(
            "Expanded Past Recruitments table on %s extra_chars=%d",
            url,
            len(extra or ""),
        )
    except Exception:
        logger.exception("Could not expand Past Recruitments on %s", url)
    return extra or ""


def _click_reveal_controls(page: Page, url: str) -> int:
    """Click Angular buttons that inject PDF hrefs (MLI list, Documents, CSR tables)."""
    clicked = 0
    try:
        clicked = int(
            page.evaluate(
                """() => {
                    const root = document.querySelector('#ProductContent, main, article') || document.body;
                    const re = /list of registered|registered\\s+mlis?|registered\\s+mis?|^documents$/i;
                    const skip = /impact assessment|tourist|west|south|north east|^north$|^east$|view more/i;
                    let n = 0;
                    const els = root.querySelectorAll('button, [role="button"], a, .mat-tab-label, .nav-link, .card, .accordion-button');
                    els.forEach((el) => {
                        const text = (el.innerText || el.getAttribute('aria-label') || '').trim();
                        if (!text || text.length > 80 || !re.test(text)) return;
                        if (skip.test(text)) return;
                        const href = (el.getAttribute('href') || el.href || '');
                        if (el.tagName === 'A' && href && !href.startsWith('#') && !href.startsWith('javascript:')) {
                            if (/\\.(pdf|docx?)($|[?#])/i.test(href)) return;
                            if (/^https?:/i.test(href) && !/#/.test(href)) return;
                        }
                        try { el.click(); n += 1; } catch (e) {}
                    });
                    return n;
                }"""
            )
            or 0
        )
    except Exception:
        logger.debug("Reveal-control click failed on %s", url)
    if clicked:
        page.wait_for_timeout(1500)
        logger.info("Clicked %d reveal control(s) on %s", clicked, url)
    return clicked


def _format_doc_link_block(rows: list[tuple[str, str]]) -> str:
    mli_lines: list[str] = []
    doc_lines: list[str] = []
    seen: set[str] = set()
    for doc_url, title in rows:
        if not doc_url or doc_url in seen:
            continue
        seen.add(doc_url)
        line = f"{title}\n{doc_url}" if title else doc_url
        blob = f"{title} {doc_url}".lower()
        if re.search(
            r"letter|undertaking|communication|registration format|information to mlis",
            blob,
        ):
            doc_lines.append(line)
        elif re.search(
            r"registered\s+mlis?|mli\s+list|list of member|list_of_registered",
            blob,
        ):
            mli_lines.append(line)
        else:
            doc_lines.append(line)
    parts: list[str] = []
    if mli_lines:
        parts.append("Registered MLIs:\n" + "\n\n".join(mli_lines))
    if doc_lines:
        parts.append("Documents:\n" + "\n\n".join(doc_lines))
    return "\n\n".join(parts)


def _enrich_policy_pdf_links(page: Page, url: str) -> str:
    """Capture policy/publication table PDF hrefs that HTML text extract drops."""
    path = (url or "").lower()
    if not any(
        part in path
        for part in (
            "/policies",
            "/isms",
            "/right-information",
            "/corporate-social",
            "/publications",
            "/circulars",
        )
    ):
        return ""
    try:
        _click_reveal_controls(page, url)
        try:
            page.wait_for_selector("table a[href], table tbody tr td, a[href*='.pdf']", timeout=8_000)
        except Exception:
            logger.debug("Policy/document table links did not appear on %s", url)
        extra = _format_doc_link_block(_extract_doc_links(page, url))
        logger.info(
            "Captured %d policy/document PDF link chars on %s",
            len(extra or ""),
            url,
        )
        return extra or ""
    except Exception:
        logger.exception("Could not capture policy PDF links on %s", url)
        return ""


def _click_all_product_surfaces(page: Page, url: str) -> int:
    """Click every tab/accordion/card on a product-details page so hidden PDF tables appear."""
    if "/product-details/" not in (url or "").lower():
        return 0
    skip = re.compile(
        r"(?is)impact assessment|tourist|share|print|facebook|twitter|linkedin|"
        r"view more|^north$|^east$|^west$|^south$"
    )
    clicked = 0
    seen: set[str] = set()
    selectors = (
        '#ProductContent [role="tab"]',
        "#ProductContent .mat-tab-label",
        "#ProductContent .accordion-button",
        "#ProductContent .mat-expansion-panel-header",
        "#ProductContent button",
        "#ProductContent .nav-link",
        "#ProductContent .card",
        'main [role="tab"]',
        "main .mat-tab-label",
        "main .accordion-button",
    )
    for sel in selectors:
        loc = page.locator(sel)
        try:
            n = loc.count()
        except Exception:
            continue
        for i in range(min(int(n), 24)):
            try:
                el = loc.nth(i)
                text = (el.inner_text(timeout=400) or "").strip()
                key = re.sub(r"\s+", " ", text.lower())[:80]
                if not key or key in seen or len(text) > 80:
                    continue
                if skip.search(key):
                    continue
                seen.add(key)
                el.click(timeout=1500)
                page.wait_for_timeout(700)
                clicked += 1
            except Exception:
                continue
    if clicked:
        try:
            page.wait_for_selector(
                "table a[href], a[href*='.pdf'], a[href*='.PDF']",
                timeout=6_000,
            )
        except Exception:
            page.wait_for_timeout(800)
        logger.info("Clicked %d product document surface(s) on %s", clicked, url)
    return clicked


def _enrich_product_documents(page: Page, url: str) -> str:
    """Click MLI/Documents cards and every product tab so hidden PDF tables appear."""
    if "/product-details/" not in (url or "").lower():
        return ""
    try:
        _click_reveal_controls(page, url)
        _click_all_product_surfaces(page, url)
        try:
            page.wait_for_selector("a[href*='.pdf'], a[href*='.PDF']", timeout=6_000)
        except Exception:
            logger.debug("No PDF anchors visible yet on %s", url)
        extra = _format_doc_link_block(_extract_doc_links(page, url))
        logger.info(
            "Captured %d product document link chars on %s",
            len(extra or ""),
            url,
        )
        return extra or ""
    except Exception:
        logger.exception("Could not capture product documents on %s", url)
        return ""


def _page_needs_hydrate(url: str, cached_content: str = "") -> bool:
    path = (url or "").lower()
    if not any(part in path for part in _HYDRATE_PATHS):
        return False
    text = (cached_content or "").lower()
    if "/product-details/" in path and (
        ".pdf" not in text
        or "/pdf/west/" in text
        or "/pdf/northeast/" in text
        or "impact assessment reports" in text
    ):
        return True
    if "/careers" in path and "past recruitments" not in text:
        return True
    if any(
        part in path
        for part in ("/policies", "/isms", "/right-information", "/corporate-social", "/publications")
    ) and ".pdf" not in text:
        return True
    return False


def _scrape_rendered_page(page: Page, url: str) -> tuple[str, str, str]:
    _wait_for_content(page)
    careers_tables = _enrich_careers_tables(page, url)
    product_links = _enrich_product_documents(page, url)
    policy_links = _enrich_policy_pdf_links(page, url)
    html = page.content()
    title = extract_title(html, fallback_url=url)
    # Prefer document.title after hydration
    try:
        live_title = page.title().strip()
        if live_title and "{{" not in live_title:
            title = live_title
    except Exception:
        pass
    content = extract_main_content(html)
    content = _IMPACT_ASSESSMENT_RE.sub("", content).strip()
    if careers_tables and "past recruitments" in (careers_tables or "").lower():
        if careers_tables not in content:
            content = (content + "\n\nPast Recruitments\n" + careers_tables).strip()
    if product_links and product_links not in content:
        content = (content + "\n\n" + product_links).strip()
    if policy_links and policy_links not in content:
        content = (content + "\n\nDocuments:\n" + policy_links).strip()
    return title, content, html


class Crawler:
    def __init__(self, root_url: str = ROOT_URL, max_depth: int = MAX_CRAWL_DEPTH) -> None:
        self.root_url = normalize_url(root_url) or ROOT_URL.rstrip("/")
        self.max_depth = max_depth
        self.robots = RobotsGuard(self.root_url)
        self.stats = CrawlStats()

    def crawl(self, page_store, doc_store=None, *, recrawl: bool = False) -> CrawlStats:
        """
        BFS crawl up to max_depth.

        - recrawl=False: reuse cached URL content; only fetch unknown URLs
        - recrawl=True: re-fetch every discovered URL
        - doc_store: if provided, every .pdf/.docx/.doc link found on a visited
          page is downloaded and cached (see download_documents()).
        """
        queue: deque[tuple[str, int]] = deque()
        seen: set[str] = set()
        content_hashes_seen: dict[str, str] = {}
        discovered_docs: dict[str, dict[str, str]] = {}

        seeds_pages, sitemap_docs = _seed_urls_from_sitemap(self.robots)
        seeds = [self.root_url] + seeds_pages
        for doc_url in sitemap_docs:
            _merge_discovered_doc(discovered_docs, doc_url)
        # Prefer English site entry
        en_home = normalize_url("https://www.ncgtc.in/en/")
        if en_home:
            seeds.insert(1, en_home)
        for seed in seeds:
            if seed not in seen:
                queue.append((seed, 0))
                seen.add(seed)

        logger.info(
            "Starting crawl root=%s depth<=%s recrawl=%s seeds=%d",
            self.root_url,
            self.max_depth,
            recrawl,
            len(queue),
        )

        with sync_playwright() as p:
            browser: Browser = launch_chromium(p, headless=True)
            context = browser.new_context(user_agent=USER_AGENT, locale="en-IN")
            page = context.new_page()
            page.set_default_timeout(REQUEST_TIMEOUT_MS)

            try:
                while queue:
                    url, depth = queue.popleft()
                    self.stats.pages_found += 1

                    if not self.robots.allowed(url):
                        self.stats.pages_skipped += 1
                        logger.info("SKIP robots.txt disallows %s", url)
                        continue

                    cached = page_store.get(url)
                    should_fetch = recrawl or cached is None or (
                        cached is not None
                        and _page_needs_hydrate(url, cached.get("content") or "")
                    )

                    title = ""
                    content = ""
                    links: list[str] = []

                    if not should_fetch and cached is not None:
                        self.stats.pages_cached += 1
                        title = cached.get("title") or ""
                        content = cached.get("content") or ""
                        logger.info("CACHE hit depth=%s url=%s", depth, url)
                        # Still visit lightly to discover links if depth allows
                        if depth < self.max_depth:
                            try:
                                page.goto(url, wait_until="domcontentloaded")
                                _wait_for_content(page)
                                if "/product-details/" in url.lower():
                                    _click_reveal_controls(page, url)
                                    _click_all_product_surfaces(page, url)
                                links = _extract_links(page, url)
                                if doc_store is not None:
                                    _record_page_docs(discovered_docs, page, url)
                            except Exception:
                                logger.exception("Link discovery failed on cached URL %s", url)
                                self.stats.errors += 1
                    else:
                        try:
                            logger.info("FETCH depth=%s url=%s", depth, url)
                            page.goto(url, wait_until="domcontentloaded")
                            title, content, _html = _scrape_rendered_page(page, url)
                            links = _extract_links(page, url) if depth < self.max_depth else []
                            if doc_store is not None:
                                _record_page_docs(discovered_docs, page, url)
                            self.stats.pages_scraped += 1
                        except Exception:
                            self.stats.errors += 1
                            logger.exception("Failed scraping %s", url)
                            continue

                    if len(content.strip()) < MIN_CONTENT_CHARS:
                        self.stats.pages_skipped += 1
                        logger.info(
                            "SKIP thin/boilerplate content (%d chars) url=%s",
                            len(content.strip()),
                            url,
                        )
                    elif not should_fetch and cached is not None:
                        # Keep cache as-is; track hash for duplicate detection later in this run
                        content_hashes_seen[url] = cached.get("content_hash") or content_fingerprint(
                            content
                        )
                    else:
                        fingerprint = content_fingerprint(content)
                        duplicate_of = None
                        for other_url, other_hash in content_hashes_seen.items():
                            if other_hash == fingerprint and other_url != url:
                                duplicate_of = other_url
                                break
                        if duplicate_of is None:
                            for other_url in content_hashes_seen:
                                other_page = page_store.get(other_url)
                                if not other_page or other_url == url:
                                    continue
                                if is_near_duplicate(content, other_page.get("content", "")):
                                    duplicate_of = other_url
                                    break

                        if duplicate_of:
                            self.stats.pages_skipped += 1
                            logger.info(
                                "SKIP duplicate/boilerplate of %s -> %s",
                                duplicate_of,
                                url,
                            )
                        else:
                            result = page_store.upsert_page(url=url, title=title, content=content)
                            content_hashes_seen[url] = fingerprint
                            logger.info(
                                "STORE %s title=%r chars=%d changed=%s",
                                "NEW" if result["is_new"] else "UPD",
                                title[:80],
                                len(content),
                                result["changed"],
                            )

                    for link in links:
                        if link in seen:
                            continue
                        if depth + 1 > self.max_depth:
                            continue
                        if not self.robots.allowed(link):
                            continue
                        seen.add(link)
                        queue.append((link, depth + 1))

                    # Small polite delay between navigations
                    time.sleep(0.35)
            finally:
                context.close()
                browser.close()

        logger.info(
            "Crawl complete found=%d scraped=%d cached=%d skipped=%d errors=%d docs_found=%d",
            self.stats.pages_found,
            self.stats.pages_scraped,
            self.stats.pages_cached,
            self.stats.pages_skipped,
            self.stats.errors,
            len(discovered_docs),
        )

        # Persist pages before the (slow) document-download phase so a mid-download
        # crash does not lose the HTML crawl work.
        try:
            page_store.save()
        except Exception:
            logger.exception("Failed to checkpoint page_store before document downloads")

        if doc_store is not None and discovered_docs:
            doc_stats = download_documents(discovered_docs, doc_store, self.robots, recrawl=recrawl)
            self.stats.docs_found = doc_stats.docs_found
            self.stats.docs_downloaded = doc_stats.docs_downloaded
            self.stats.docs_cached = doc_stats.docs_cached
            self.stats.docs_errors = doc_stats.docs_errors
            try:
                doc_store.save()
            except Exception:
                logger.exception("Failed to checkpoint doc_store after document downloads")

        return self.stats


def crawl_site(page_store, doc_store=None, *, recrawl: bool = False) -> CrawlStats:
    return Crawler().crawl(page_store, doc_store, recrawl=recrawl)
