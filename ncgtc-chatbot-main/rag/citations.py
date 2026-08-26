"""Single citation policy: one most-related official URL per user question.

Fact questions (about us, establishment, what is NCGTC) get the matching HTML
page. Circular / letter / PDF asks get the matching official file. Random
retrieved PDFs are never dumped onto the answer.
"""

from __future__ import annotations

import logging
import re
from typing import Literal

from rag.urls import (
    canonical_public_url,
    citation_title,
    is_official_pdf_url,
    is_public_http_url,
)
from rag.aliases import alias_kind, alias_path_needles

logger = logging.getLogger("ncgtc.rag.citations")

QueryKind = Literal[
    "document",
    "organization",
    "careers",
    "products",
    "policies",
    "publications",
    "contact",
    "investment",
    "general",
]

_STOP = frozenset(
    {
        "the",
        "and",
        "for",
        "this",
        "that",
        "with",
        "from",
        "what",
        "when",
        "where",
        "which",
        "about",
        "please",
        "give",
        "tell",
        "document",
        "file",
        "pdf",
        "page",
        "link",
        "url",
        "official",
        "website",
        "ncgtc",
        "how",
        "can",
        "have",
        "want",
        "need",
        "more",
        "under",
        "from",
    }
)

_DISTINCTIVE = frozenset(
    {
        "isms",
        "privacy",
        "ucf",
        "ulb",
        "crgss",
        "mcgs",
        "msme",
        "eclgs",
        "cgss",
        "cgsmf",
        "cgfmu",
        "cgssi",
        "cgsel",
        "crgftlih",
        "crgss",
        "cgfsd",
        "mli",
        "mlis",
        "whatsnew",
        "circular",
        "circulars",
        "cgfssd",
        "cgse",
        "gfcd",
    }
)

_DOCUMENT_RE = re.compile(
    r"(?is)\b("
    r"pdf|pdfs|circulars?|letter|letters|notification|guidelines?|"
    r"whats\s*new|what'?s\s+new|download|"
    r"letter\s+to\s+mlis?|open\s+(the\s+)?(document|pdf|file|circular|letter)|"
    r"official\s+document|"
    r"documents?|"
    r"mli\s+lists?|registered\s+mlis?|list\s+of\s+registered|"
    r"member\s+lending\s+institutions?|\bmlis?\b"
    r")\b"
)
_ORG_RE = re.compile(
    r"(?is)\b("
    r"about\s+us|about\s+(the\s+)?(company|ncgtc)|what\s+is\s+ncgtc|"
    r"who\s+is\s+ncgtc|organisation|organization|background|"
    r"establish(ed|ment)|incorporat(ed|ion)|founded|set\s+up|"
    r"when\s+was\s+ncgtc|company\s+profile|trustee\s+company"
    r")\b"
)
_CAREERS_RE = re.compile(
    r"(?is)\b("
    r"careers?|recruitments?|vacancies|vacancy|job\s+openings?|"
    r"past\s+recruitments?|corrigendum|walk[- ]in|on[- ]roll|"
    r"contract\s+positions?"
    r")\b"
)
_PRODUCTS_RE = re.compile(
    r"(?is)\b("
    r"products?|schemes?|guarantee\s+scheme|mcgs|eclgs|cgfmu|cgsmf|"
    r"cgssi|cgss|crgss|cgfssd|cgse|gfcd|stand\s*up\s*india|"
    r"mu\s+scheme|micro\s+units?|\bucf\b|ulbs?|"
    r"gscd|seoe|caece|crgftlih|cgsnpf|cgfel|cgfsd|cgff|lgscas|"
    r"cgsmfi|mcgsmsme|credit\s+guarantee\s+products?|\bcgtmse\b"
    r")\b"
)
_NAMED_POLICY_FILE_RE = re.compile(
    r"(?is)\b("
    r"information\s+security(\s+policy)?|"
    r"privacy\s+policy|"
    r"isms\s+polic(?:y|ies)|"
    r"corporate\s+social\s+responsibility(\s+policy)?|"
    r"suo\s+moto"
    r")\b"
)
_POLICIES_RE = re.compile(
    r"(?is)\b("
    r"polic(?:y|ies)|rti|right\s+to\s+information|csr|"
    r"isms|privacy\s+policy|suo\s+moto"
    r")\b"
)
_PUBLICATIONS_RE = re.compile(
    r"(?is)\b("
    r"publications?|annual\s+reports?|financials?|journal"
    r")\b"
)
_CONTACT_RE = re.compile(
    r"(?is)\b("
    r"contact|phone|email|address|helpline|grievance"
    r")\b"
)
_INVEST_RE = re.compile(
    r"(?is)\b("
    r"(can\s+i|may\s+i|how\s+(do|can)\s+i|want\s+to|i\s+have)\b.{0,40}\b"
    r"invest(ed|ing|ment)?|"
    r"invest(ed|ing|ment)?\s+(in\s+)?ncgtc|"
    r"buy\s+(ncgtc\s+)?(shares?|stock|bonds?)|"
    r"put\s+my\s+money"
    r")\b"
)

_SECTION_PATHS: dict[QueryKind, tuple[str, ...]] = {
    "organization": (
        "/en/organization",
        "/en/background",
        "/en/vision",
        "/en/logo",
    ),
    "careers": ("/en/careers",),
    "products": ("/en/curated/all-schemes-overview", "/en/product-details/", "/en/products"),
    "policies": (
        "/en/policies",
        "/en/isms-policies",
        "/en/right-information",
        "/en/corporate-social",
        "/content/policies",
    ),
    "publications": (
        "/en/publications",
        "/en/annualreports",
        "/content/policiesfinancials",
        "annual_report",
    ),
    "contact": ("/en/contact",),
}

_CANONICAL_PAGES: dict[QueryKind, tuple[str, str]] = {
    "organization": ("https://www.ncgtc.in/en/Organization", "Organization"),
    "careers": ("https://www.ncgtc.in/en/Careers", "Careers"),
    "products": ("https://www.ncgtc.in/en/products", "Products"),
    "policies": ("https://www.ncgtc.in/en/Policies", "Policies"),
    "publications": ("https://www.ncgtc.in/en/Publications", "Publications"),
    "contact": ("https://www.ncgtc.in/en/contact-us", "Contact Us"),
}

_CURATED_TO_PUBLIC = {
    "https://www.ncgtc.in/en/curated/organization-facts": "https://www.ncgtc.in/en/Organization",
    "https://www.ncgtc.in/en/curated/eclgs-5-0-facts": (
        "https://www.ncgtc.in/en/product-details/ECLGS5/"
        "Emergency-Credit-Line-Guarantee-Scheme-(ECLGS)-5.0"
    ),
    "https://www.ncgtc.in/en/curated/cgss-facts": (
        "https://www.ncgtc.in/en/product-details/CGSS/"
        "Credit-Guarantee-Scheme-for-Start-ups-(CGSS)"
    ),
    "https://www.ncgtc.in/en/curated/cgfsi-slabs": (
        "https://www.ncgtc.in/en/product-details/CGFSI/"
        "Credit-Guarantee-Scheme-for-Stand-Up-India-(CGSSI)"
    ),
    "https://www.ncgtc.in/en/curated/cgfmu-portfolio": (
        "https://www.ncgtc.in/en/product-details/CGFMU/"
        "Credit-Guarantee-Fund-for-Micro-Units-(CGFMU)"
    ),
    "https://www.ncgtc.in/en/curated/trustee-role": "https://www.ncgtc.in/en/Organization",
    "https://www.ncgtc.in/en/curated/all-schemes-overview": "https://www.ncgtc.in/en/products",
    "https://www.ncgtc.in/en/curated/cgtmse-not-ncgtc": "https://www.ncgtc.in/en/products",
}

_SCHEME_PATHS: tuple[tuple[str, str], ...] = (
    ("cgfmu", "/product-details/CGFMU/"),
    ("mudra", "/product-details/CGFMU/"),
    ("mcgsmsme", "/product-details/MCGSMSME/"),
    ("mcgs", "/product-details/MCGSMSME/"),
    ("eclgs5", "/product-details/ECLGS5/"),
    ("eclgs", "/product-details/ECLGS/"),
    ("cgssi", "/product-details/CGFSI/"),
    ("cgfsi", "/product-details/CGFSI/"),
    ("standup", "/product-details/CGFSI/"),
    ("crgss", "/product-details/CRGSS/"),
    ("cgsnpf", "/product-details/CGSNPF/"),
    ("cgs-npf", "/product-details/CGSNPF/"),
    ("crgftlih", "/product-details/CRGFSLIH/"),
    ("crgfslih", "/product-details/CRGFSLIH/"),
    ("cgsmfi2", "/product-details/CGSMFI2/"),
    ("cgsmfi", "/product-details/MFI/"),
    ("cgss", "/product-details/CGSS/"),
    ("cgse", "/product-details/CGSE/"),
    ("seoe", "/product-details/SEOE/"),
    ("caece", "/product-details/CAECE/"),
    ("gscd", "/product-details/GSCD/"),
    ("lgscatss", "/product-details/LGSCATSS/"),
    ("lgscas", "/product-details/LGSCAS/"),
    ("cgfel", "/product-details/CGFEL/"),
    ("cgsel", "/product-details/CGFEL/"),
    ("cgfsd", "/product-details/CGFSD/"),
    ("cgff", "/product-details/CGFF/"),
)

_NOISE_URL = ("cookie", "disclaimer", "terms-of", "sitemap", "/en/disclaimer")
_LINK_ASK_RE = re.compile(
    r"(?is)\b(link|url|open(\s+the)?\s+(document|pdf|file|circular|letter)|"
    r"download|pdf|circulars?|letter)\b"
)
_TRAILING_SOURCE_RE = re.compile(
    r"(?:\n+\s*(?:Document:\s*[^\n]+\n)?https?://[^\s\n]+)+\s*$",
    re.I,
)


_SCHEME_NAME_PHRASES: tuple[tuple[str, str], ...] = (
    (r"eclgs\s*5(?:\.0)?", "ECLGS5"),
    (r"microfinance\s+institutions?\s*-?\s*2(?:\.0)?", "CGSMFI2"),
    (r"cgsmfi\s*-?\s*2(?:\.0)?", "CGSMFI2"),
    (r"mutual\s+credit\s+guarantee|mcgs\s*-?\s*msme", "MCGSMSME"),
    (r"corporate\s+debt|guarantee\s+scheme\s+for\s+corporate", "GSCD"),
    (r"emerging\s+export", "SEOE"),
    (r"e-?commerce\s+exporters?", "CAECE"),
    (r"low\s+income\s+housing|crgftlih|crgfslih", "CRGFSLIH"),
    (r"e-?nwr|cgs-?npf", "CGSNPF"),
    (r"covid[\s-]*affected\s+tourism|lgscatss", "LGSCATSS"),
    (r"education\s+loans?", "CGFEL"),
    (r"skill\s+development", "CGFSD"),
    (r"factoring", "CGFF"),
    (r"micro\s+units?|mudra", "CGFMU"),
    (r"stand[\s-]*up\s+india", "CGFSI"),
    (r"start-?ups?", "CGSS"),
    (r"exporters?(?!\s+opportunities)", "CGSE"),
)


_MLI_ELIGIBILITY_RE = re.compile(
    r"(?is)\b("
    r"who\s+can\s+(join|become|register|be|act)|"
    r"how\s+(can|do|to)\s+.{0,40}(join|become|register)|"
    r"eligib|"
    r"criteria.{0,50}(mli|member\s+lending)|"
    r"(mli|member\s+lending).{0,50}eligib|"
    r"what\s+is\s+(an?\s+)?mli|"
    r"meaning\s+of\s+(an?\s+)?mli|"
    r"join\s+as\s+(a\s+)?"
    r")\b"
)
_MLI_MENTION_RE = re.compile(
    r"(?is)\b(mlis?|member\s+lending\s+institutions?)\b"
)
_MLI_LIST_RE = re.compile(
    r"(?is)\b("
    r"mli\s+lists?|"
    r"list\s+of\s+(the\s+)?(registered\s+)?mlis?|"
    r"list\s+of\s+registered(\s+member)?(\s+lending)?\s+institutions?|"
    r"registered\s+(mlis?|institutions?)|"
    r"registered\s+member\s+lending|"
    r"names?\s+of\s+(the\s+)?(registered\s+)?(mlis?|member\s+lending)|"
    r"which\s+(banks?|institutions?|lenders?|mlis?)\s+(under|for|of|in)|"
    r"which\s+(banks?|institutions?|lenders?|mlis?)\b|"
    r"(give|show|share|provide)\s+(me\s+)?(the\s+)?(registered\s+)?mlis?|"
    r"mlis?\s+(for|of|under|in|list)|"
    r"top\s+mlis?"
    r")\b"
)
_BARE_ALL_SCHEMES_RE = re.compile(
    r"(?is)^\s*(i\s+)?(want\s+)?("
    r"all|all\s+of\s+(them|it)|yes\s+all|ok(ay)?\s+all|list\s+all"
    r")\s*\??\s*$"
)

_DOC_ENUM_RE = re.compile(
    r"(?is)\b("
    r"all\s+(the\s+)?(related\s+)?documents?|"
    r"all\s+related\s+(files?|pdfs?|docs?)|"
    r"every\s+document|"
    r"whole\s+(set\s+of\s+)?documents?|"
    r"how\s+many\s+documents?|"
    r"list\s+all\s+(the\s+)?(files?|pdfs?|documents?)|"
    r"complete\s+list\s+of\s+(the\s+)?(files?|pdfs?|documents?)|"
    r"all\s+(the\s+)?(files?|pdfs?)\s+(for|related|under|of)|"
    r"documents?\s+related\s+to|"
    r"related\s+documents?"
    r")\b"
)
_BARE_ALL_DOCS_RE = re.compile(
    r"(?is)^\s*(all|every|whole)\s+(the\s+)?(related\s+)?(documents?|docs?|files?|pdfs?)\s*\??\s*$"
)
_POLICY_CATALOGUE_RE = re.compile(
    r"(?is)\b("
    r"how\s+many\s+polic(?:y|ies|es)|"
    r"number\s+of\s+polic(?:y|ies)|"
    r"list\s+(of\s+)?(all\s+)?(the\s+)?polic(?:y|ies)|"
    r"all\s+(the\s+)?polic(?:y|ies)|"
    r"what\s+polic(?:y|ies)|"
    r"which\s+polic(?:y|ies)|"
    r"polic(?:y|ies)\s+(provided|offered|published|does\s+ncgtc)"
    r")\b"
)
_GALLERY_RE = re.compile(
    r"(?is)\b(photo\s*galler(?:y|ies)|image\s*galler(?:y|ies)|\bgaller(?:y|ies)\b)\b"
)


def is_mli_eligibility_query(query: str) -> bool:
    """Who can become an MLI / what an MLI is — not a registered-institution list."""
    q = query or ""
    if not _MLI_MENTION_RE.search(q):
        return False
    return bool(_MLI_ELIGIBILITY_RE.search(q))


def is_mli_list_query(query: str) -> bool:
    """True for registered-MLI / bank-list asks, regardless of word order."""
    q = query or ""
    if is_mli_eligibility_query(q):
        return False
    return bool(_MLI_LIST_RE.search(q))


def is_mli_names_query(query: str) -> bool:
    """User wants institution names from the list, not only the PDF link."""
    q = query or ""
    if not is_mli_list_query(q):
        return False
    return bool(
        re.search(
            r"(?is)\b("
            r"names?|named|which|who|top|banks?|institutions?|"
            r"list\s+of|give\s+(me\s+)?(the\s+)?(names?|banks?)"
            r")\b",
            q,
        )
    ) or not re.search(r"(?is)\b(pdf|link|url|download|open)\b", q)


def is_document_enumeration_query(query: str) -> bool:
    """True when the user wants every file for a product, not a top-K sample."""
    q = query or ""
    if is_mli_list_query(q) and not re.search(
        r"(?is)\b(all|every|whole)\s+(the\s+)?(related\s+)?documents?\b", q
    ):
        return False
    return bool(_DOC_ENUM_RE.search(q) or _BARE_ALL_DOCS_RE.match(q.strip()))


def is_policy_catalogue_query(query: str) -> bool:
    """How many / list all NCGTC policies (not credit-guarantee schemes)."""
    return bool(_POLICY_CATALOGUE_RE.search(query or ""))


def is_gallery_query(query: str) -> bool:
    return bool(_GALLERY_RE.search(query or ""))


def is_list_of_schemes_query(query: str) -> bool:
    q = query or ""
    if is_mli_list_query(q) or is_document_enumeration_query(q):
        return False
    if _BARE_ALL_SCHEMES_RE.match(q.strip()):
        return True
    return bool(
        re.search(
            r"(?is)\b("
            r"list\s+(of\s+)?(all\s+)?(the\s+)?(current\s+)?(products?|schemes?)|"
            r"name\s+of\s+(the\s+)?(list\s+of\s+)?(all\s+)?(the\s+)?(current\s+)?(products?|schemes?)|"
            r"names?\s+of\s+(all\s+)?(the\s+)?(current\s+)?(products?|schemes?)|"
            r"(products?|schemes?)\s+names?|"
            r"different\s+(products?|schemes?)|"
            r"what\s+(credit\s+guarantee\s+)?(products?|schemes?)|"
            r"which\s+(products?|schemes?)|"
            r"all\s+(the\s+)?(current\s+)?(products?|schemes?)|"
            r"credit\s+guarantee\s+products?"
            r")\b",
            q,
        )
    )


def query_scheme_codes(query: str) -> tuple[str, ...]:
    """Official product-details scheme codes named in the question."""
    q = (query or "").lower()
    found: list[str] = []

    def _add(code: str) -> None:
        code = (code or "").upper()
        if code and code not in found:
            found.append(code)

    for pattern, code in _SCHEME_NAME_PHRASES:
        if re.search(pattern, q, re.I):
            _add(code)
    for token, path in _SCHEME_PATHS:
        if not re.search(rf"\b{re.escape(token)}\b", q):
            continue
        match = re.search(r"/product-details/([^/]+)/", path, re.I)
        if match:
            _add(match.group(1).upper())
    for path in alias_path_needles(query):
        match = re.search(r"/product-details/([^/]+)/", path, re.I)
        if match:
            _add(match.group(1).upper())
    if re.search(r"(?is)\beclgs\s*5(?:\.0)?\b|\beclgs5\b|\(eclgs\)\s*5", q):
        found = [c for c in found if c != "ECLGS"]
        if "ECLGS5" not in found:
            found.insert(0, "ECLGS5")
    elif re.search(r"(?is)\beclgs\b", q):
        found = [c for c in found if c != "ECLGS5"]
        if "ECLGS" not in found:
            found.append("ECLGS")
    if any(c in {"CGSMFI2"} for c in found):
        found = [c for c in found if c not in {"MFI", "CGSMFI"}]
    if any(c in {"CAECE", "SEOE"} for c in found):
        found = [c for c in found if c != "CGSE"]
    # Bare "mli of MSME" with no other scheme → MCGS-MSME list.
    if is_mli_list_query(q) and not found and re.search(r"(?is)\bmsmes?\b", q):
        _add("MCGSMSME")
    if (
        not found
        and re.search(r"(?is)\bmsmes?\b", q)
        and (
            is_document_enumeration_query(q)
            or re.search(r"(?is)\b(documents?|guidelines?|pdfs?)\b", q)
        )
    ):
        _add("MCGSMSME")
    return tuple(found)


def query_kind(query: str) -> QueryKind:
    q = (query or "").strip()
    if not q:
        return "general"
    if _INVEST_RE.search(q):
        return "investment"
    if is_gallery_query(q):
        return "contact"
    if is_policy_catalogue_query(q):
        return "policies"
    if is_mli_eligibility_query(q):
        return "organization"
    if is_list_of_schemes_query(q):
        return "products"
    if is_document_enumeration_query(q):
        return "document"
    if _DOCUMENT_RE.search(q) and not is_policy_catalogue_query(q):
        return "document"
    if _CAREERS_RE.search(q):
        return "careers"
    if _ORG_RE.search(q):
        return "organization"
    named = alias_kind(q)
    if named:
        return named
    if _POLICIES_RE.search(q):
        return "policies"
    if _PUBLICATIONS_RE.search(q):
        return "publications"
    if _CONTACT_RE.search(q):
        return "contact"
    if _PRODUCTS_RE.search(q):
        return "products"
    return "general"


def is_named_policy_document_query(query: str) -> bool:
    """True when the user named a published policy file, not just the Policies page."""
    return bool(_NAMED_POLICY_FILE_RE.search(query or ""))


def is_official_document_query(query: str) -> bool:
    return query_kind(query) == "document" or is_named_policy_document_query(query)


def is_company_fact_query(query: str) -> bool:
    return query_kind(query) in {"organization", "careers", "contact"}


def is_section_page_query(query: str) -> bool:
    return query_kind(query) in {
        "organization",
        "careers",
        "products",
        "policies",
        "publications",
        "contact",
    }


def is_personal_investment_query(query: str) -> bool:
    return query_kind(query) == "investment"


def section_needles(query: str) -> tuple[str, ...]:
    """URL substrings to pin into retrieval for this question."""
    if is_mli_eligibility_query(query):
        return (
            "/en/curated/trustee-role",
            "/en/curated/organization-facts",
            "/en/organization",
        )
    kind = query_kind(query)
    if kind == "products":
        q = (query or "").lower()
        if re.search(r"(?i)\bcgtmse\b", query or ""):
            return ("/en/curated/cgtmse-not-ncgtc", "/en/curated/all-schemes-overview")
        found: list[str] = []
        for token, path in _SCHEME_PATHS:
            if re.search(rf"\b{re.escape(token)}\b", q) and path not in found:
                found.append(path)
        for path in alias_path_needles(query):
            if path not in found:
                found.append(path)
        covid_eclgs = bool(re.search(r"(?is)\beclgs\b", q)) and bool(
            re.search(r"(?is)\b(covid|lockdown|29\s*feb|29/02/2020)\b", q)
        )
        if covid_eclgs:
            found = [p for p in found if "ECLGS5" not in p]
            if "/product-details/ECLGS/" not in found:
                found.insert(0, "/product-details/ECLGS/")
        elif re.search(r"(?is)\beclgs\s*5(?:\.0)?\b|\beclgs5\b", q):
            found = [p for p in found if p != "/product-details/ECLGS/"]
            if "/product-details/ECLGS5/" not in found:
                found.insert(0, "/product-details/ECLGS5/")
        elif re.search(r"(?is)\beclgs\b", q):
            found = [p for p in found if "ECLGS5" not in p]
            if "/product-details/ECLGS/" not in found:
                found.insert(0, "/product-details/ECLGS/")
        if found:
            return tuple(found[:2])
        return ("/en/curated/all-schemes-overview", "/en/products")
    if kind == "policies":
        q = (query or "").lower()
        if re.search(r"(?is)\bright\s+to\s+information\b|\brti\b", query or ""):
            return ("/en/right-information", "/en/Right-Information")
        extra: list[str] = list(_SECTION_PATHS["policies"])
        for path in alias_path_needles(query):
            if path not in extra:
                extra.append(path)
        if "isms" in q or "information security" in q:
            extra.extend(
                (
                    "information_security_policy",
                    "isms_pl_01",
                    "/pdf/policies/ncgtc_isms",
                )
            )
        if "privacy" in q or "isms" in q:
            extra.extend(("privacy_policy", "isms_pl_26"))
        if "csr" in q or "corporate social" in q:
            extra.append("corporate-social")
        if "rti" in q or "suo" in q:
            extra.append("right-information")
        return tuple(dict.fromkeys(extra))
    if kind == "document":
        codes = query_scheme_codes(query)
        found = [f"/product-details/{code}/" for code in codes]
        if found:
            found.append("/content/products/")
            return tuple(found)
        return ()
    return _SECTION_PATHS.get(kind) or ()


def url_section_score(kind: QueryKind, url: str) -> int:
    return _section_bonus(kind, url)


def citation_limit(query: str) -> int:
    kind = query_kind(query)
    if kind == "investment":
        return 0
    q = (query or "").lower()
    # ISMS category lists two files; a named single policy stays at one URL.
    if is_named_policy_document_query(query) and re.search(r"(?i)\bisms\b", q):
        if not re.search(r"(?i)information\s+security|privacy\s+policy", q):
            return 2
    if kind == "document" and is_mli_list_query(query):
        return 1
    if kind == "document" and re.search(
        r"(?is)\b(documents?|mlis?|list of|guidelines?)\b", q
    ):
        return 3
    return 1


def _query_tokens(query: str) -> set[str]:
    return {
        t
        for t in re.findall(r"[a-z0-9]{3,}", (query or "").lower())
        if t not in _STOP
    }


def _word_hits(tokens: set[str], blob: str) -> int:
    text = (blob or "").lower().replace("_", " ").replace("-", " ")
    hits = 0
    for token in tokens:
        if re.search(rf"\b{re.escape(token)}\b", text):
            hits += 1
    return hits


def _section_bonus(kind: QueryKind, url: str, *, query: str = "", src: dict | None = None) -> int:
    u = (url or "").lower()
    needles = _SECTION_PATHS.get(kind) or ()
    score = 0
    for needle in needles:
        if needle in u:
            score += 40
            break
    policy_pdf = u.endswith(".pdf") and any(
        part in u
        for part in (
            "isms",
            "privacy_policy",
            "information_security",
            "/pdf/policies/",
        )
    )
    if kind in {"organization", "careers", "contact", "products", "publications"} and u.endswith(
        ".pdf"
    ):
        score -= 60
    if kind == "policies" and u.endswith(".pdf") and not policy_pdf:
        score -= 60
    if kind == "policies" and policy_pdf:
        score += 55
    if kind == "document" and u.endswith(".pdf"):
        score += 25
        meta = src or {}
        blob = " ".join(
            [
                u,
                str(meta.get("parent_url") or ""),
                str(meta.get("scheme_code") or ""),
                str(meta.get("title") or ""),
            ]
        ).lower()
        codes = query_scheme_codes(query)
        if codes and any(code.lower() in blob for code in codes):
            score += 40
    if kind == "organization" and "/en/organization" in u:
        score += 40
    if kind == "careers" and "/en/careers" in u:
        score += 50
    q = (query or "").lower()
    if kind == "policies" and re.search(r"(?is)\bright\s+to\s+information\b|\brti\b", query or ""):
        if "right-information" in u:
            score += 80
        elif "isms" in u:
            score -= 50
    if kind == "products" and re.search(r"(?i)\bcgtmse\b", query or ""):
        if "cgtmse-not-ncgtc" in u:
            score += 80
        elif "/product-details/" in u:
            score -= 40
    if any(noise in u for noise in _NOISE_URL):
        score -= 80
    return score


def _source_rank(
    kind: QueryKind, query: str, src: dict
) -> tuple[int, int, int, int]:
    url = canonical_public_url(str(src.get("url") or ""))
    title = str(src.get("title") or "")
    tokens = _query_tokens(query)
    blob = f"{title} {url} {src.get('parent_url') or ''} {src.get('scheme_code') or ''}"
    hits = _word_hits(tokens, blob)
    distinctive = bool(tokens & _DISTINCTIVE) and _word_hits(tokens & _DISTINCTIVE, blob) > 0
    section = _section_bonus(kind, url, query=query, src=src)
    if kind == "products":
        for token, path in _SCHEME_PATHS:
            if token in tokens and path.lower() in url.lower():
                section += 50
                break
        else:
            for path in alias_path_needles(query):
                if path.lower() in url.lower():
                    section += 50
                    break
    is_pdf = 1 if is_official_pdf_url(url) else 0
    if kind == "products" and is_list_of_schemes_query(query):
        if "/en/products" in url.lower() or "all-schemes-overview" in url.lower():
            section += 80
        elif "/product-details/" in url.lower():
            section -= 20
        elif "trustee" in url.lower() or "/en/organization" in url.lower():
            section -= 40
    if kind == "document" or is_named_policy_document_query(query):
        extra = 0
        if is_mli_list_query(query):
            codes = query_scheme_codes(query)
            blob_l = blob.lower()
            if "registered_mli_list_8038a79254" in url.lower():
                extra -= 12
            elif codes and any(c.lower() in blob_l for c in codes) and "mli" in blob_l:
                extra += 12
        return (hits + extra, 1 if distinctive else 0, is_pdf, section)
    if kind in {
        "organization",
        "careers",
        "contact",
        "products",
        "policies",
        "publications",
        "general",
    }:
        return (section, hits, 1 if distinctive else 0, -is_pdf)
    return (section, hits, 1 if distinctive else 0, -is_pdf)


def _source_stem(url: str) -> str:
    name = canonical_public_url(url).rsplit("/", 1)[-1].lower()
    name = re.sub(r"_[0-9a-f]{8,}(?=\.(pdf|docx?)$)", "", name, flags=re.I)
    name = re.sub(r"\.(pdf|docx?)$", "", name, flags=re.I)
    return re.sub(r"[^a-z0-9]+", "", name)


def _remap_public_url(url: str) -> str:
    public = canonical_public_url(url)
    return _CURATED_TO_PUBLIC.get(public, public)


def _normalize_source(src: dict) -> dict[str, str] | None:
    raw_url = str(src.get("url") or "")
    url = _remap_public_url(raw_url)
    if not url or not is_public_http_url(url):
        return None
    if "/chat/documents/" in url:
        return None
    public = canonical_public_url(raw_url)
    if "/content/products/mli-lists/" in public.lower() or re.search(
        r"list_of_registered_mlis_[a-z0-9]+_2026-2027\.pdf", public, re.I
    ):
        match = re.search(
            r"(?:MLI_List_|List_of_Registered_MLIs_)([A-Za-z0-9]+)",
            public,
            re.I,
        )
        code = match.group(1).upper() if match else ""
        from rag.urls import official_product_page

        live = official_product_page(code) if code else ""
        parent = canonical_public_url(str(src.get("parent_url") or ""))
        url = live or parent or url
    title = citation_title(str(src.get("title") or "NCGTC"), raw_url or url)
    if "/en/curated/" in raw_url.lower() and "/en/organization" in url.lower():
        title = "Organization"
    out = {"title": title or "NCGTC", "url": url}
    st = str(src.get("source_type") or "").strip()
    if st:
        out["source_type"] = st
    parent = str(src.get("parent_url") or "").strip()
    if parent:
        out["parent_url"] = parent
    code = str(src.get("scheme_code") or "").strip()
    if code:
        out["scheme_code"] = code
    return out


def canonical_page_urls() -> set[str]:
    """Fixed section-home URLs always allowed in a grounded answer."""
    urls = {canonical_public_url(url) for url, _title in _CANONICAL_PAGES.values()}
    urls.update(_CURATED_TO_PUBLIC.values())
    urls.add("https://www.ncgtc.in/")
    urls.add("https://www.ncgtc.in/en/contact-us")
    urls.add("https://www.ncgtc.in/en/products")
    urls.discard("")
    return urls


def _canonical_source(kind: QueryKind) -> dict[str, str] | None:
    page = _CANONICAL_PAGES.get(kind)
    if not page:
        return None
    url, title = page
    return {"title": title, "url": url, "source_type": "html_page"}


def select_citation_sources(
    query: str,
    sources: list[dict] | None,
    *,
    answer_text: str = "",
) -> list[dict[str, str]]:
    """Return 0–2 official sources, most related to this question."""
    kind = query_kind(query)
    limit = citation_limit(query)
    if limit == 0:
        return []

    cleaned: list[dict[str, str]] = []
    seen: set[str] = set()
    for raw in sources or []:
        item = _normalize_source(raw)
        if not item or item["url"] in seen:
            continue
        seen.add(item["url"])
        cleaned.append(item)

    if kind == "document" or is_named_policy_document_query(query):
        try:
            from ingestion.sqlite_kb import lexical_document_hits

            for hit in lexical_document_hits(query, top_k=6):
                meta = dict(hit.get("metadata") or {})
                item = _normalize_source(
                    {
                        "title": meta.get("title") or "",
                        "url": meta.get("source_url") or meta.get("url") or "",
                        "source_type": meta.get("source_type") or "linked_pdf",
                        "parent_url": meta.get("parent_url") or "",
                        "scheme_code": meta.get("scheme_code") or "",
                    }
                )
                if not item or item["url"] in seen:
                    continue
                seen.add(item["url"])
                cleaned.append(item)
        except Exception:
            logger.exception("citation: lexical merge failed")

    if not cleaned:
        fallback = _canonical_source(kind)
        return [fallback] if fallback else []

    cleaned.sort(key=lambda src: _source_rank(kind, query, src), reverse=True)
    collapsed: list[dict[str, str]] = []
    seen_stems: set[str] = set()
    for src in cleaned:
        stem = _source_stem(src["url"])
        if stem:
            if stem in seen_stems:
                continue
            seen_stems.add(stem)
        collapsed.append(src)
    cleaned = collapsed

    if kind in {
        "organization",
        "careers",
        "contact",
        "products",
        "policies",
        "publications",
        "general",
    }:
        tokens = _query_tokens(query)
        filtered: list[dict[str, str]] = []
        for src in cleaned:
            u = src["url"].lower()
            if any(noise in u for noise in _NOISE_URL):
                continue
            if is_official_pdf_url(src["url"]):
                if _word_hits(tokens, f"{src['title']} {src['url']}") < 2:
                    continue
            filtered.append(src)
        if filtered:
            cleaned = filtered

    if is_mli_list_query(query):
        mli_like: list[dict[str, str]] = []
        for src in cleaned:
            blob = f"{src.get('title') or ''} {src.get('url') or ''}".lower()
            if re.search(r"letter to mli|undertaking|registration format", blob):
                continue
            if re.search(
                r"registered\s+mlis?|mli\s+list|list of registered|list_of_registered",
                blob,
            ):
                mli_like.append(src)
        if mli_like:
            cleaned = mli_like

    picked = cleaned[:limit]
    if answer_text:
        named = [s for s in picked if s["url"] in answer_text]
        if named:
            picked = named[:limit]
    if not picked:
        fallback = _canonical_source(kind)
        if fallback:
            picked = [fallback]
    logger.info(
        "citation kind=%s limit=%d picked=%s",
        kind,
        limit,
        [s["url"] for s in picked],
    )
    return picked


def should_append_urls(query: str, answer_text: str, sources: list[dict]) -> bool:
    """Put a URL in the message body only for document / explicit link asks."""
    kind = query_kind(query)
    if kind == "investment" or not sources:
        return False
    if kind == "document" or is_named_policy_document_query(query):
        return True
    return bool(_LINK_ASK_RE.search(query or ""))


def _strip_trailing_source_urls(text: str, sources: list[dict]) -> str:
    body = (text or "").rstrip()
    urls = {canonical_public_url(str(s.get("url") or "")) for s in sources}
    urls.discard("")
    while True:
        match = _TRAILING_SOURCE_RE.search(body)
        if not match:
            break
        block = match.group(0)
        if urls and any(url in block for url in urls):
            body = body[: match.start()].rstrip()
            continue
        if "ncgtc.in" in block.lower():
            body = body[: match.start()].rstrip()
            continue
        break
    return body


_SOURCE_LINE_RE = re.compile(r"(?im)^\s*Sources?:\s*(.+)$")


def extract_cited_titles(answer_text: str) -> list[str]:
    """Pull the title(s) the model actually cited from its own answer text."""
    if not answer_text:
        return []
    m = _SOURCE_LINE_RE.search(answer_text)
    if not m:
        return []
    raw = m.group(1)
    parts = re.split(r",|\band\b", raw)
    return [p.strip().strip(".") for p in parts if p.strip()]


def _title_similarity(a: str, b: str) -> float:
    a_tokens = set(re.findall(r"[a-z0-9]+", a.lower()))
    b_tokens = set(re.findall(r"[a-z0-9]+", b.lower()))
    if not a_tokens or not b_tokens:
        return 0.0
    return len(a_tokens & b_tokens) / len(a_tokens | b_tokens)


def resolve_cited_sources(
    answer_text: str,
    accepted_sources: list[dict],
    *,
    fallback: list[dict] | None = None,
) -> list[dict]:
    """
    Re-select citation URL(s) to match what the model actually said,
    instead of the pre-generation query-based ranking.
    """
    cited_titles = extract_cited_titles(answer_text)
    if not cited_titles or not accepted_sources:
        return fallback if fallback is not None else accepted_sources

    matched: list[dict] = []
    seen_urls: set[str] = set()
    for cited in cited_titles:
        best_src, best_score = None, 0.0
        for src in accepted_sources:
            score = _title_similarity(cited, str(src.get("title") or ""))
            if score > best_score:
                best_src, best_score = src, score
        if (
            best_src is not None
            and best_score >= 0.4
            and str(best_src.get("url") or "") not in seen_urls
        ):
            matched.append(best_src)
            seen_urls.add(str(best_src.get("url") or ""))

    if matched:
        logger.info(
            "resolve_cited_sources: cited=%s matched=%s",
            cited_titles,
            [s.get("title") for s in matched],
        )
        return matched
    logger.warning(
        "resolve_cited_sources: model cited %r but none matched accepted_sources titles=%s",
        cited_titles,
        [s.get("title") for s in accepted_sources],
    )
    return fallback if fallback is not None else accepted_sources


def append_citation_urls(
    text: str,
    sources: list[dict],
    *,
    query: str = "",
    already_selected: bool = False,
) -> str:
    """Append selected official URL(s) when the user asked for the file."""
    body = (text or "").rstrip()
    chosen = list(sources or []) if already_selected else select_citation_sources(
        query, sources, answer_text=body
    )
    if not should_append_urls(query, body, chosen):
        return _strip_trailing_source_urls(body, chosen)
    blocks: list[str] = []
    for src in chosen:
        url = src["url"]
        if url in body:
            continue
        title = src["title"]
        if is_official_pdf_url(url):
            blocks.append(f"Document: {title}\n{url}")
        else:
            blocks.append(url)
    if not blocks:
        return body
    return body + "\n\n" + "\n\n".join(blocks)


def finalize_answer_citations(
    text: str,
    sources: list[dict],
    *,
    query: str = "",
    already_selected: bool = False,
) -> str:
    """Single post-process: one matching URL in chips; body URL only for files."""
    return append_citation_urls(
        text, sources, query=query, already_selected=already_selected
    )
