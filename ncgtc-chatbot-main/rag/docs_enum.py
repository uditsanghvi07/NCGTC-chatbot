"""Deterministic full-corpus document enumeration (not similarity top-K)."""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path

from config import DATA_DIR, OFFICIAL_SITE_URL
from rag.citations import query_scheme_codes
from rag.urls import canonical_public_url, citation_title, official_product_page

logger = logging.getLogger("ncgtc.rag.docs_enum")

_COVERAGE_PATH = DATA_DIR / "crawl_coverage.json"


def _scheme_label(query: str, codes: tuple[str, ...]) -> str:
    if len(codes) == 1:
        return codes[0]
    if codes:
        return ", ".join(codes)
    return "the requested product"


def _gap_urls_for(codes: tuple[str, ...]) -> list[str]:
    if not _COVERAGE_PATH.is_file():
        return []
    try:
        raw = json.loads(_COVERAGE_PATH.read_text(encoding="utf-8"))
    except Exception:
        logger.exception("Could not read crawl coverage report")
        return []
    products = raw.get("products") or {}
    missing: list[str] = []
    for code in codes:
        rec = products.get(code) or products.get(code.upper()) or {}
        for item in rec.get("missing_from_kb") or []:
            url = canonical_public_url(str(item.get("url") or item or ""))
            if url:
                missing.append(url)
    return list(dict.fromkeys(missing))


def _cite_doc_url(url: str, codes: tuple[str, ...] | list[str]) -> str:
    public = canonical_public_url(url)
    if "/content/products/mli-lists/" in public.lower() and codes:
        return official_product_page(str(codes[0])) or public
    return public


def format_enumeration_answer(
    query: str,
    docs: list[dict],
    *,
    codes: tuple[str, ...] | None = None,
) -> str:
    wanted = codes or query_scheme_codes(query)
    label = _scheme_label(query, wanted)
    unique: list[dict] = []
    seen: set[str] = set()
    for rec in docs:
        url = _cite_doc_url(str(rec.get("url") or ""), wanted)
        if not url or url in seen:
            continue
        seen.add(url)
        title = citation_title(str(rec.get("title") or ""), str(rec.get("url") or url))
        unique.append({"title": title or url, "url": url})

    n = len(unique)
    lines = [f"Found {n} documents for {label}:", ""]
    for rec in unique:
        lines.append(rec["title"])
        lines.append(rec["url"])
        lines.append("")
    body = "\n".join(lines).rstrip()

    if wanted:
        parents = [
            canonical_public_url(str(d.get("parent_url") or ""))
            for d in docs
        ]
        product_page = next((p for p in parents if "/product-details/" in p.lower()), "")
        if not product_page:
            product_page = official_product_page(wanted[0])
        else:
            live = official_product_page(wanted[0])
            if live and len(live) >= len(product_page):
                product_page = live
        body += (
            f"\n\nOfficial product page (live website may list additional files):\n"
            f"{product_page}"
        )

    gaps = _gap_urls_for(wanted)
    if gaps:
        body += (
            "\n\nThis indexed list is not the full live website set. "
            f"{len(gaps)} linked file(s) on the product page are not yet in the knowledge base. "
            f"Please also check {OFFICIAL_SITE_URL} after a recrawl, or open the product page above."
        )
    else:
        body += (
            "\n\nThis is the complete list currently indexed from published NCGTC material. "
            "If a file was added on the live website after the last crawl, it will not appear here."
        )
    body += (
        f"\n\nWould you like the registered MLI names for {label}, "
        "or details from any one of these documents?"
    )
    return body


def enumerate_for_query(query: str) -> tuple[str, list[dict]]:
    """Return (answer_text, source dicts) or ("", []) when no scheme / no docs."""
    codes = query_scheme_codes(query)
    if not codes:
        return "", []
    try:
        from ingestion.sqlite_kb import enumerate_scheme_documents

        docs = enumerate_scheme_documents(codes)
    except Exception:
        logger.exception("enumerate_for_query failed")
        return "", []
    if not docs:
        return "", []
    text = format_enumeration_answer(query, docs, codes=codes)
    sources = []
    seen: set[str] = set()
    for d in docs:
        url = _cite_doc_url(str(d.get("url") or ""), codes)
        if not url or url in seen:
            continue
        seen.add(url)
        sources.append(
            {
                "title": citation_title(str(d.get("title") or ""), str(d.get("url") or url)),
                "url": url,
            }
        )
    return text, sources


_MLI_SKIP_LINE_RE = re.compile(
    r"(?is)^("
    r"---\s*page\b|"
    r"sr\.?\s*no\.?|"
    r"mli\s+name|"
    r"list of registered|"
    r"scheme name\s*:"
    r")"
)
_MLI_FAKE_PDF_RE = re.compile(
    r"(?i)/content/products/mli-lists/|"
    r"list_of_registered_mlis_[a-z0-9]+_2026-2027\.pdf"
)


def _is_mli_list_record(rec: dict) -> bool:
    title = str(rec.get("title") or "")
    url = str(rec.get("url") or "")
    blob = f"{title} {url}".lower()
    if re.search(r"letter to mli|undertaking|registration format", blob):
        return False
    return bool(
        re.search(
            r"(registered\s+(mlis?|institutions?)|mli\s+list|list_of_registered_mlis|"
            r"list of registered|member\s+lending\s+institution|mli_list)",
            blob,
        )
    )


def _mli_cite_url(rec: dict, code: str) -> str:
    url = canonical_public_url(str(rec.get("url") or ""))
    if url and not _MLI_FAKE_PDF_RE.search(url):
        return url
    parent = canonical_public_url(str(rec.get("parent_url") or ""))
    live = official_product_page(code)
    if live:
        return live
    return parent or url


def _extract_mli_pdf_text(rec: dict) -> str:
    path = Path(str(rec.get("local_path") or ""))
    if not path.is_file():
        url = str(rec.get("url") or "")
        try:
            from config import DOWNLOADED_DOCS_DIR, DOWNLOADED_DOCS_INDEX_PATH
            from ingestion.doc_store import DocStore

            store = DocStore(DOWNLOADED_DOCS_INDEX_PATH, DOWNLOADED_DOCS_DIR)
            cached = store.get(url)
            if cached:
                path = Path(str(cached.get("local_path") or ""))
        except Exception:
            logger.exception("MLI local path lookup failed")
    if not path.is_file():
        return ""
    try:
        from documents.extractors.pdf_ext import extract_text_pdf

        return extract_text_pdf(path) or ""
    except Exception:
        logger.exception("MLI PDF extract failed path=%s", path)
        return ""


def _format_mli_names(text: str) -> str:
    lines: list[str] = []
    for raw in (text or "").splitlines():
        line = raw.strip()
        if not line or _MLI_SKIP_LINE_RE.match(line) or re.fullmatch(r"\d+", line):
            continue
        if lines and lines[-1] == line:
            continue
        lines.append(line)
    return "\n".join(lines).strip()


def enumerate_mli_for_query(query: str) -> tuple[str, list[dict]]:
    """Registered MLI names from the scheme's list PDF, with a live URL."""
    codes = query_scheme_codes(query)
    if not codes:
        return "", []
    try:
        from ingestion.sqlite_kb import enumerate_scheme_documents

        docs = enumerate_scheme_documents(codes)
    except Exception:
        logger.exception("enumerate_mli_for_query failed")
        return "", []
    mli_docs = [d for d in docs if _is_mli_list_record(d)]
    if not mli_docs:
        return "", []

    def _date_key(rec: dict) -> str:
        url = str(rec.get("url") or "")
        parts = [p for p in url.split("/") if p]
        for part in parts:
            if re.fullmatch(r"20\d{6}", part) or re.fullmatch(r"\d{10,}", part):
                return part
        return ""

    mli_docs.sort(key=_date_key, reverse=True)
    rec = mli_docs[0]
    names = _format_mli_names(_extract_mli_pdf_text(rec))
    if not names:
        from ingestion.sqlite_kb import chunks_for_urls

        hits = chunks_for_urls([str(rec.get("url") or "")], top_k=16)
        blob = "\n".join(str(h.get("content") or "") for h in hits)
        names = _format_mli_names(blob)
    if not names:
        return "", []

    code = codes[0]
    label = _scheme_label(query, codes)
    cite = _mli_cite_url(rec, code)
    product = official_product_page(code)
    title = citation_title(str(rec.get("title") or ""), str(rec.get("url") or cite))
    body = (
        f"Registered Member Lending Institutions under {label}:\n\n"
        f"{names}\n\n"
        f"Document: {title}\n{cite}"
    )
    if product and product.rstrip("/") != cite.rstrip("/"):
        body += f"\n\nOfficial product page:\n{product}"
    sources = [{"title": title, "url": cite}]
    if product:
        sources.append({"title": label, "url": product})
    return body, sources


def enumerate_schemes_catalogue() -> tuple[str, list[dict]]:
    """Full official scheme names from curated overview — not an LLM summary."""
    path = DATA_DIR / "curated" / "ncgtc_all_schemes_overview.txt"
    if not path.is_file():
        logger.warning("schemes catalogue file missing: %s", path)
        return "", []
    names: list[str] = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.lower().startswith("do not"):
            continue
        if line.startswith("NCGTC ("):
            continue
        if "(" in line and ")" in line:
            names.append(line)
    if not names:
        return "", []
    lines = [
        "NCGTC currently manages these credit guarantee schemes. Official names:",
        "",
    ]
    for i, name in enumerate(names, 1):
        lines.append(f"{i}. {name}")
    body = "\n".join(lines)
    body += (
        f"\n\nOfficial products page:\n{OFFICIAL_SITE_URL}"
        "\n\nWhich scheme would you like details, documents, or the registered MLI list for? "
        "Please name one product so I do not mix schemes."
    )
    sources = [{"title": "NCGTC", "url": OFFICIAL_SITE_URL}]
    return body, sources


def enumerate_policies_for_query() -> tuple[str, list[dict]]:
    try:
        from ingestion.sqlite_kb import enumerate_policy_documents

        docs = enumerate_policy_documents()
    except Exception:
        logger.exception("enumerate_policies_for_query failed")
        return "", []
    if not docs:
        return "", []
    unique: list[dict] = []
    seen: set[str] = set()
    for rec in docs:
        url = canonical_public_url(str(rec.get("url") or ""))
        if not url or url in seen:
            continue
        seen.add(url)
        unique.append(
            {
                "title": citation_title(str(rec.get("title") or ""), url),
                "url": url,
            }
        )
    n = len(unique)
    lines = [
        f"NCGTC publishes {n} policy documents in the indexed official material "
        "(these are corporate policies such as ISMS, Privacy, CSR and RTI — "
        "not the credit guarantee schemes).",
        "",
    ]
    for rec in unique:
        lines.append(rec["title"] or rec["url"])
        lines.append(rec["url"])
        lines.append("")
    body = "\n".join(lines).rstrip()
    body += (
        f"\n\nOfficial Policies page:\nhttps://www.ncgtc.in/en/Policies"
        f"\n\nWould you like the full text of any one policy, for example ISMS or CSR?"
    )
    sources = [{"title": r["title"], "url": r["url"]} for r in unique]
    sources.insert(
        0,
        {"title": "Policies", "url": "https://www.ncgtc.in/en/Policies"},
    )
    return body, sources
