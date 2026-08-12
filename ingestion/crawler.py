"""Playwright-based crawler for ncgtc.in (JS-rendered Angular site)."""

from __future__ import annotations

import hashlib
import logging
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

logger = logging.getLogger("ncgtc.ingest.crawler")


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
        for match in __import__("re").findall(r"<loc>\s*([^<]+)\s*</loc>", resp.text):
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


def _resolve_same_domain_absolute(href: str, base_url: str) -> str | None:
    """
    Like normalize_url but does NOT reject document extensions — used only for
    discovering downloadable .pdf/.docx/.doc links, never for page navigation.
    """
    if not href:
        return None
    href = href.strip()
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
    return absolute


def _extract_doc_links(page: Page, base_url: str) -> list[str]:
    """
    Find .pdf/.docx/.doc links on the current rendered page. This site's actual
    information is heavily document-based, so these are captured for download —
    never silently dropped as "assets" the way normalize_url() treats them for
    page-navigation purposes.
    """
    hrefs = page.eval_on_selector_all(
        "a[href]",
        "els => els.map(e => e.href || e.getAttribute('href') || '')",
    )
    docs: list[str] = []
    for href in hrefs:
        absolute = _resolve_same_domain_absolute(href, base_url)
        if absolute and _doc_extension_of(absolute):
            docs.append(absolute)
    return list(dict.fromkeys(docs))


def download_documents(
    doc_urls: set[str],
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
    """
    stats = CrawlStats()
    for url in sorted(doc_urls):
        stats.docs_found += 1
        ext = _doc_extension_of(url)
        if not ext:
            continue
        if not robots.allowed(url):
            logger.info("SKIP doc robots.txt disallows %s", url)
            continue

        cached = doc_store.get(url)
        local_path = doc_store.local_path_for(url, ext)
        # Recover from on-disk files even if the JSON index was never saved
        # (e.g. process killed mid-download).
        if not recrawl and local_path.is_file() and local_path.stat().st_size > 0:
            raw = local_path.read_bytes()
            content_hash = hashlib.sha256(raw).hexdigest()
            title = urlparse(url).path.rsplit("/", 1)[-1] or url
            doc_store.upsert_doc(
                url=url,
                title=title,
                local_path=local_path,
                content_hash=content_hash,
                doc_type=ext.lstrip("."),
            )
            stats.docs_cached += 1
            logger.info("DOC DISK CACHE hit url=%s bytes=%d", url, len(raw))
            continue
        if cached and not recrawl:
            local = Path(cached.get("local_path") or "")
            if local.is_file():
                stats.docs_cached += 1
                logger.info("DOC CACHE hit url=%s", url)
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

        title = urlparse(url).path.rsplit("/", 1)[-1] or url
        result = doc_store.upsert_doc(
            url=url,
            title=title,
            local_path=local_path,
            content_hash=content_hash,
            doc_type=ext.lstrip("."),
        )
        stats.docs_downloaded += 1
        logger.info(
            "DOC %s url=%s bytes=%d changed=%s",
            "NEW" if result["is_new"] else "UPD",
            url,
            total,
            result["changed"],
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


def _scrape_rendered_page(page: Page, url: str) -> tuple[str, str, str]:
    _wait_for_content(page)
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
        discovered_docs: set[str] = set()

        seeds_pages, sitemap_docs = _seed_urls_from_sitemap(self.robots)
        seeds = [self.root_url] + seeds_pages
        discovered_docs.update(sitemap_docs)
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
            browser: Browser = p.chromium.launch(headless=True)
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
                    should_fetch = recrawl or cached is None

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
                                links = _extract_links(page, url)
                                if doc_store is not None:
                                    discovered_docs.update(_extract_doc_links(page, url))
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
                                discovered_docs.update(_extract_doc_links(page, url))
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
