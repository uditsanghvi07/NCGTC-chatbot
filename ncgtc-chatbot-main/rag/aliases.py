"""Canonical NCGTC scheme/policy aliases so short asks (UCF, ECLGS, ISMS) retrieve.

Unknown acronyms are not invented: only names that appear in official product
URLs or the static policy map are expanded.
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from functools import lru_cache
from typing import Literal
from urllib.parse import unquote

logger = logging.getLogger("ncgtc.rag.aliases")

AliasKind = Literal["products", "policies"]

_GENERIC = frozenset(
    {
        "the",
        "and",
        "for",
        "with",
        "from",
        "under",
        "fund",
        "scheme",
        "schemes",
        "credit",
        "guarantee",
        "india",
        "covid",
        "msme",
        "msmes",
        "mfi",
        "mfis",
        "nwr",
        "loan",
        "loans",
        "based",
        "basedpledge",
        "start",
        "startup",
        "startups",
        "exporters",
        "education",
        "skill",
        "factoring",
        "housing",
        "urban",
        "cities",
        "water",
        "growth",
        "new",
        "old",
        "pdf",
        "doc",
        "ncgtc",
    }
)

_PRODUCT_URL_RE = re.compile(
    r"(?i)/en/product-details/([^/]+)/([^/?#]+)"
)
_PAREN_RE = re.compile(r"\(([^)]+)\)")
_TOKEN_RE = re.compile(r"\b[a-zA-Z][a-zA-Z0-9]{1,14}\b")


@dataclass(frozen=True)
class Alias:
    key: str
    expansion: str
    path: str
    kind: AliasKind


_POLICY_SEED: tuple[Alias, ...] = (
    Alias("rti", "Right to Information RTI Suo Moto Disclosure", "/en/Right-Information", "policies"),
    Alias("isms", "ISMS Information Security Policy Privacy Policy", "information_security_policy", "policies"),
    Alias("csr", "Corporate Social Responsibility Policy", "corporate-social", "policies"),
    Alias(
        "cgsel",
        "Credit Guarantee Fund Scheme for Education Loans CGFEL",
        "/product-details/CGFEL/",
        "products",
    ),
)

# Fallback if scrape index is missing — still cover the common short asks.
_PRODUCT_SEED: tuple[Alias, ...] = (
    Alias(
        "ucf",
        "Urban Challenge Fund UCF Credit Repayment Guarantee Sub-Scheme CRGSS",
        "/product-details/CRGSS/",
        "products",
    ),
    Alias(
        "ulb",
        "Urban Local Bodies ULB Urban Challenge Fund UCF CRGSS",
        "/product-details/CRGSS/",
        "products",
    ),
    Alias(
        "ulbs",
        "Urban Local Bodies ULBs Urban Challenge Fund UCF CRGSS",
        "/product-details/CRGSS/",
        "products",
    ),
    Alias("crgss", "Credit Repayment Guarantee Sub-Scheme CRGSS Urban Challenge Fund UCF", "/product-details/CRGSS/", "products"),
    Alias(
        "cgfmu",
        "Credit Guarantee Fund for Micro Units CGFMU portfolio guarantee MUDRA",
        "/product-details/CGFMU/",
        "products",
    ),
    Alias("mudra", "MUDRA CGFMU Credit Guarantee Fund for Micro Units portfolio", "/product-details/CGFMU/", "products"),
    Alias(
        "eclgs5",
        "Emergency Credit Line Guarantee Scheme ECLGS 5.0 Operational Guidelines 08 May 2026",
        "/product-details/ECLGS5/",
        "products",
    ),
    Alias(
        "eclgs",
        "Emergency Credit Line Guarantee Scheme ECLGS 5.0 ECLGS5 Operational Guidelines",
        "/product-details/ECLGS5/",
        "products",
    ),
    Alias("mcgs", "Mutual Credit Guarantee Scheme for MSMEs MCGS-MSME", "/product-details/MCGSMSME/", "products"),
    Alias(
        "cgssi",
        "Credit Guarantee Scheme for Stand Up India CGSSI CGFSI greenfield slab cover",
        "/product-details/CGFSI/",
        "products",
    ),
    Alias(
        "cgfsi",
        "Credit Guarantee Scheme for Stand Up India CGSSI CGFSI greenfield slab cover",
        "/product-details/CGFSI/",
        "products",
    ),
    Alias(
        "cgss",
        "Credit Guarantee Scheme for Start-ups CGSS DPIIT start-ups",
        "/product-details/CGSS/",
        "products",
    ),
    Alias("cgse", "Credit Guarantee Scheme for Exporters CGSE", "/product-details/CGSE/", "products"),
    Alias("seoe", "Support for Emerging Export Opportunities SEOE", "/product-details/SEOE/", "products"),
    Alias("caece", "Credit Assistance for E-Commerce Exporters CAECE", "/product-details/CAECE/", "products"),
    Alias("gscd", "Guarantee Scheme for Corporate Debt GSCD", "/product-details/GSCD/", "products"),
    Alias("lgscas", "Loan Guarantee Scheme for COVID Affected Sectors LGSCAS", "/product-details/LGSCAS/", "products"),
    Alias("cgsnpf", "Credit Guarantee Scheme for e-NWR based Pledge Financing CGS-NPF", "/product-details/CGSNPF/", "products"),
    Alias("cgsmfi2", "Credit Guarantee Scheme for Microfinance Institutions 2.0 CGSMFI-2.0", "/product-details/CGSMFI2/", "products"),
    Alias("cgsmfi", "Credit Guarantee Scheme for MFIs CGSMFI", "/product-details/MFI/", "products"),
    Alias("lgscatss", "Loan Guarantee Scheme for Covid affected Tourism Service Sector LGSCATSS", "/product-details/LGSCATSS/", "products"),
    Alias("crgftlih", "Credit Risk Guarantee Fund Trust for Low Income Housing CRGFTLIH CRGFSLIH", "/product-details/CRGFSLIH/", "products"),
    Alias("cgfsd", "Credit Guarantee Fund Scheme for Skill Development CGFSD", "/product-details/CGFSD/", "products"),
    Alias("cgff", "Credit Guarantee Fund Scheme for Factoring CGFF", "/product-details/CGFF/", "products"),
    Alias("cgfel", "Credit Guarantee Fund Scheme for Education Loans CGFEL", "/product-details/CGFEL/", "products"),
)


def _code_keys(code: str) -> set[str]:
    c = re.sub(r"[^a-z0-9]", "", (code or "").lower())
    if len(c) < 3 or c in _GENERIC:
        return set()
    keys = {c}
    m = re.match(r"^([a-z]+)(\d+.*)?$", c)
    if m and len(m.group(1)) >= 3 and m.group(1) not in _GENERIC:
        keys.add(m.group(1))
    if c.startswith("mcgs") and len(c) > 4:
        keys.add("mcgs")
    return keys


def _paren_keys(raw: str) -> set[str]:
    text = (raw or "").strip()
    if not text:
        return set()
    keys = set()
    compact = re.sub(r"[^a-z0-9]", "", text.lower())
    if 3 <= len(compact) <= 16 and compact not in _GENERIC:
        keys.add(compact)
    base = re.split(r"[-_\s/]+", text.lower())[0]
    base_c = re.sub(r"[^a-z0-9]", "", base)
    if 3 <= len(base_c) <= 16 and base_c not in _GENERIC:
        keys.add(base_c)
    return keys


def _aliases_from_product_url(url: str) -> list[Alias]:
    match = _PRODUCT_URL_RE.search(url or "")
    if not match:
        return []
    code, slug = match.group(1), unquote(match.group(2))
    expansion = re.sub(r"[-_]+", " ", slug)
    expansion = re.sub(r"\s+", " ", expansion).strip()
    if code.upper() not in expansion.upper():
        expansion = f"{expansion} {code}"
    path = f"/product-details/{code}/"
    keys = _code_keys(code)
    for paren in _PAREN_RE.findall(slug):
        keys |= _paren_keys(paren)
    out: list[Alias] = []
    for key in keys:
        out.append(Alias(key=key, expansion=expansion, path=path, kind="products"))
    return out


def _iter_known_urls() -> list[str]:
    urls: list[str] = []
    try:
        from config import SCRAPED_PAGES_PATH

        path = SCRAPED_PAGES_PATH
        if path.is_file():
            raw = json.loads(path.read_text(encoding="utf-8"))
            pages = raw.get("pages", raw)
            if isinstance(pages, dict):
                urls.extend(str(k) for k in pages.keys())
    except Exception:
        logger.exception("alias catalog: failed reading scraped pages")
    return urls


@lru_cache(maxsize=1)
def alias_catalog() -> dict[str, Alias]:
    """Map lowercase alias → official expansion + page path."""
    catalog: dict[str, Alias] = {}
    for item in _POLICY_SEED + _PRODUCT_SEED:
        catalog.setdefault(item.key, item)
    for url in _iter_known_urls():
        for item in _aliases_from_product_url(url):
            catalog.setdefault(item.key, item)
    logger.info("alias catalog size=%d", len(catalog))
    return catalog


_COVID_ECLGS_RE = re.compile(
    r"(?is)\b(covid|lockdown|29\s*feb|29/02/2020|february\s*2020)\b"
)
_ECLGS5_RE = re.compile(r"(?is)\beclgs\s*5(\.0)?\b|\beclgs5\b")
_STANDUP_RE = re.compile(r"(?is)\bstand[\s-]?up(\s+india)?\b|\bcgfsi\b|\bcgssi\b")


def find_aliases(query: str) -> list[Alias]:
    q = (query or "").strip()
    if not q:
        return []
    catalog = alias_catalog()
    compact = re.sub(r"[^a-z0-9]+", "", q.lower())
    found: list[Alias] = []
    seen: set[str] = set()

    def _add(key: str) -> None:
        item = catalog.get(key)
        if item and item.key not in seen:
            found.append(item)
            seen.add(item.key)

    if _ECLGS5_RE.search(q):
        _add("eclgs5")
    elif re.search(r"(?is)\beclgs\b", q) and _COVID_ECLGS_RE.search(q):
        found.append(
            Alias(
                key="eclgs",
                expansion="Emergency Credit Line Guarantee Scheme ECLGS COVID 2020 closed for issue of guarantees",
                path="/product-details/ECLGS/",
                kind="products",
            )
        )
        seen.add("eclgs")
        seen.add("eclgs5")
    if _STANDUP_RE.search(q):
        _add("cgfsi")
        seen.add("cgssi")
    whole = catalog.get(compact)
    if whole and whole.key not in seen:
        found.append(whole)
        seen.add(whole.key)
    for token in _TOKEN_RE.findall(q):
        item = catalog.get(token.lower())
        if item and item.key not in seen:
            found.append(item)
            seen.add(item.key)
    return found


def expand_known_aliases(query: str) -> str:
    """Append official names for known acronyms; leave unknown tokens unchanged."""
    q = re.sub(r"\s+", " ", (query or "").strip())
    if not q:
        return ""
    hits = find_aliases(q)
    if not hits:
        return q
    extra = [hit.expansion for hit in hits if hit.expansion.lower() not in q.lower()]
    if not extra:
        return q
    return (q + " " + " ".join(extra)).strip()


def alias_kind(query: str) -> AliasKind | None:
    hits = find_aliases(query)
    if not hits:
        return None
    kinds = {h.kind for h in hits}
    if "products" in kinds:
        return "products"
    if "policies" in kinds:
        return "policies"
    return None


def alias_path_needles(query: str) -> tuple[str, ...]:
    paths: list[str] = []
    for hit in find_aliases(query):
        if hit.path and hit.path not in paths:
            paths.append(hit.path)
    return tuple(paths[:3])
