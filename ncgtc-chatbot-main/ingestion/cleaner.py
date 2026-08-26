"""HTML cleaning and readable text extraction for scraped pages."""

from __future__ import annotations

import hashlib
import re
from urllib.parse import urlparse

from bs4 import BeautifulSoup, Tag

# Regions that are almost always chrome / noise on ncgtc.in
_REMOVE_TAGS = (
    "script",
    "style",
    "noscript",
    "svg",
    "iframe",
    "canvas",
    "form",
    "button",
    "input",
    "select",
    "textarea",
    "nav",
    "footer",
    "header",
    "aside",
)

_REMOVE_SELECTORS = (
    "nav",
    "header",
    "footer",
    "aside",
    ".navbar",
    ".header-wrapper",
    ".footer",
    ".modal",
    ".offcanvas",
    ".language-dropdown",
    ".lang-dropdown",
    ".Skip-btn",
    ".menu-btn",
    "#scroll",
    "[role='navigation']",
)

_BOILERPLATE_PATTERNS = (
    re.compile(r"skip to main content", re.I),
    re.compile(r"^\s*(english|hindi\s*\(india\))\s*$", re.I),
    re.compile(r"^\s*(login|eclgs login|mli login|ncgtc staff login)\s*$", re.I),
    re.compile(r"^\s*a\+\s*a\s*a-\s*$", re.I),
)

_ANGULAR_EXPR = re.compile(r"\{\{[\s\S]*?\}\}")
_WS = re.compile(r"[ \t]+")
_MULTI_NL = re.compile(r"\n{3,}")


def _cell_text(cell: Tag) -> str:
    text = cell.get_text(" ", strip=True)
    text = _ANGULAR_EXPR.sub(" ", text)
    text = _WS.sub(" ", text).strip()
    hrefs: list[str] = []
    for anchor in cell.find_all("a", href=True):
        href = str(anchor.get("href") or "").strip()
        if ".pdf" not in href.lower():
            continue
        if href.startswith("/"):
            href = "https://www.ncgtc.in" + href
        try:
            from rag.urls import canonical_public_url

            href = canonical_public_url(href) or href
        except Exception:
            pass
        if href and href not in hrefs:
            hrefs.append(href)
    if hrefs:
        text = (text + " " + " ".join(hrefs)).strip()
    return text


def _orphan_pdf_block(root: Tag) -> str:
    """PDF hrefs that sit outside tables (Documents cards, MLI list anchors)."""
    lines: list[str] = []
    seen: set[str] = set()
    for anchor in root.find_all("a", href=True):
        href = str(anchor.get("href") or "").strip()
        if not href or ".pdf" not in href.lower():
            continue
        if any(part in href.lower().replace("\\", "/") for part in (
            "/pdf/west/",
            "/pdf/south/",
            "/pdf/east/",
            "/pdf/northeast/",
            "/pdf/north/",
        )):
            continue
        if href.startswith("/"):
            href = "https://www.ncgtc.in" + href
        try:
            from rag.urls import canonical_public_url

            href = canonical_public_url(href) or href
        except Exception:
            pass
        if not href or href in seen:
            continue
        seen.add(href)
        label = _ANGULAR_EXPR.sub(" ", anchor.get_text(" ", strip=True))
        label = _WS.sub(" ", label).strip()
        lines.append(f"{label}\n{href}" if label else href)
    return "\n\n".join(lines)


def _table_to_text(table: Tag) -> str:
    """Convert HTML tables to readable line-oriented text (keeps fee/eligibility structure)."""
    rows: list[str] = []
    for tr in table.find_all("tr"):
        cells = tr.find_all(["th", "td"])
        if not cells:
            continue
        values = [_cell_text(c) for c in cells]
        values = [v for v in values if v]
        if values:
            rows.append(" | ".join(values))
    if not rows:
        return ""
    return "TABLE:\n" + "\n".join(rows)


def _replace_tables(soup: BeautifulSoup) -> None:
    for table in list(soup.find_all("table")):
        text = _table_to_text(table)
        replacement = soup.new_string("\n" + text + "\n") if text else soup.new_string("")
        table.replace_with(replacement)


def _looks_boilerplate(line: str) -> bool:
    stripped = line.strip()
    if not stripped:
        return True
    if _ANGULAR_EXPR.fullmatch(stripped):
        return True
    return any(p.search(stripped) for p in _BOILERPLATE_PATTERNS)


def extract_title(html: str, fallback_url: str = "") -> str:
    soup = BeautifulSoup(html, "lxml")
    if soup.title and soup.title.string:
        title = soup.title.get_text(" ", strip=True)
        title = _ANGULAR_EXPR.sub(" ", title).strip()
        if title:
            return title
    h1 = soup.find("h1")
    if h1:
        title = h1.get_text(" ", strip=True)
        title = _ANGULAR_EXPR.sub(" ", title).strip()
        if title:
            return title
    path = urlparse(fallback_url).path.strip("/")
    return path.replace("-", " ").replace("_", " ").title() if path else "NCGTC"


def extract_main_content(html: str) -> str:
    """
    Strip nav/footer/scripts and return readable main text.
    Tables are preserved as pipe-separated rows.
    """
    soup = BeautifulSoup(html, "lxml")

    for tag_name in _REMOVE_TAGS:
        for node in soup.find_all(tag_name):
            node.decompose()

    for selector in _REMOVE_SELECTORS:
        for node in soup.select(selector):
            node.decompose()

    _replace_tables(soup)

    main = (
        soup.find(id="ProductContent")
        or soup.find("main")
        or soup.find(attrs={"role": "main"})
        or soup.find("article")
        or soup.body
        or soup
    )

    raw = main.get_text("\n", strip=False)
    raw = _ANGULAR_EXPR.sub(" ", raw)

    lines: list[str] = []
    for line in raw.splitlines():
        cleaned = _WS.sub(" ", line).strip()
        if _looks_boilerplate(cleaned):
            continue
        lines.append(cleaned)

    text = "\n".join(lines)
    text = _MULTI_NL.sub("\n\n", text).strip()
    extra = _orphan_pdf_block(main)
    if extra:
        for url in extra.split():
            if url.startswith("http") and url.lower() not in text.lower():
                text = (text + "\n\nDocuments:\n" + extra).strip()
                break
    return text


def content_fingerprint(content: str) -> str:
    normalized = _WS.sub(" ", content or "").strip().lower()
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def is_near_duplicate(content_a: str, content_b: str, threshold: float = 0.97) -> bool:
    """Cheap similarity check for boilerplate / mirror pages."""
    a = set((_WS.sub(" ", content_a or "").lower()).split())
    b = set((_WS.sub(" ", content_b or "").lower()).split())
    if not a or not b:
        return False
    overlap = len(a & b) / max(len(a | b), 1)
    return overlap >= threshold
