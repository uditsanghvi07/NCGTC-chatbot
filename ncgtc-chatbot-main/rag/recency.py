"""Recency helpers — prefer up-to-date facts for 'current' questions.

Leadership-role vocabulary lives in ONE place (_ROLE_TERM_GROUPS /
_EXTRA_LEADERSHIP_TERMS below) and every regex that needs to recognize role
words — the broad "is this even about leadership" check, the narrower
role-boost table, and the query-expansion table — is derived from it.
Adding a new role (e.g. a future Chief Risk Officer) means adding one entry
to _ROLE_SPECS, not hunting down five separate hand-typed regexes.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

_MONTHS = {
    "january": 1,
    "jan": 1,
    "february": 2,
    "feb": 2,
    "march": 3,
    "mar": 3,
    "april": 4,
    "apr": 4,
    "may": 5,
    "june": 6,
    "jun": 6,
    "july": 7,
    "jul": 7,
    "august": 8,
    "aug": 8,
    "september": 9,
    "sept": 9,
    "sep": 9,
    "october": 10,
    "oct": 10,
    "november": 11,
    "nov": 11,
    "december": 12,
    "dec": 12,
}

# Any 4-digit year 1900-2099 — shared by every date/year regex below so the
# range only needs updating in one place. (Previously hardcoded 3 different
# ways across this file; one of them — requested_year — was stuck matching
# only 2010-2029.)
_YEAR_TOKEN = r"(?:19|20)\d{2}"
_YEAR_RE = re.compile(rf"\b({_YEAR_TOKEN})\b")

# Live org pages should beat old appointment circulars / AGM notices.
# Left as literal NCGTC page-title phrases on purpose — this is ground truth
# about the actual site structure, not something inferable generically. If
# the site's page titles change, update this list (or swap it for a
# config-driven list read from the crawler's sitemap).
_ORG_PAGE_RE = re.compile(
    r"(?i)("
    r"board\s*of\s*directors|boardofdirectors|"
    r"management\s*team|managementteam|"
    r"ceomessage|ceo'?s?\s*message|"
    r"organization|organisation|directory|"
    r"about\s+us|leadership"
    r")"
)

# ---------------------------------------------------------------------------
# Canonical leadership-role vocabulary (single source of truth)
# ---------------------------------------------------------------------------


def _alt(terms) -> re.Pattern[str]:
    """Compile `terms` into one case-insensitive \\b(term1|term2|...)\\b pattern."""
    return re.compile(rf"(?i)\b({'|'.join(terms)})\b")


_ROLE_TERM_GROUPS: dict[str, tuple[str, ...]] = {
    "coo": (r"coo", r"chief\s+operating(\s+officer)?"),
    "cfo": (r"cfo", r"chief\s+financial(\s+officer)?"),
    "cs": (r"company\s+secretary", r"cs"),
    "chairman": (r"chairman", r"chairperson"),
    "md": (r"managing\s+director", r"md"),
    "ceo": (r"ceo", r"chief\s+executive(\s+officer)?", r"whole[-\s]?time\s+director"),
}
_EXTRA_LEADERSHIP_TERMS = (
    r"cto",
    r"cio",
    r"cro",
    r"leadership",
    r"board\s+of\s+directors",
    r"management\s+team",
    r"head\s+of\s+ncgtc",
)

# Broad "is this query/chunk about a leadership role at all" check.
_LEADERSHIP_RE = _alt(
    [t for terms in _ROLE_TERM_GROUPS.values() for t in terms] + list(_EXTRA_LEADERSHIP_TERMS)
)

_HISTORICAL_RE = re.compile(
    rf"(?is)\b("
    rf"who\s+was|former|previous|earlier|then|"
    rf"in\s+({_YEAR_TOKEN})|during\s+({_YEAR_TOKEN})|"
    rf"as\s+of\s+({_YEAR_TOKEN}|january|february|march|april|may|june|"
    rf"july|august|september|october|november|december)|"
    rf"appointed\s+in|before\s+{_YEAR_TOKEN}|until\s+{_YEAR_TOKEN}"
    rf")\b"
)

_AS_ON_RE = re.compile(
    r"(?i)as\s+on\s+(january|february|march|april|may|june|july|august|"
    r"september|october|november|december)\s+(\d{4})"
)
_DATE_COLON_RE = re.compile(
    r"(?i)date:\s*(january|february|march|april|may|june|july|august|"
    r"september|october|november|december)\s+(\d{1,2}),?\s+(\d{4})"
)
_LONG_DATE_RE = re.compile(
    r"(?i)\b(january|february|march|april|may|june|july|august|"
    r"september|october|november|december)\s+(\d{1,2}),?\s+(\d{4})\b"
)
_FY_RE = re.compile(
    rf"(?i)\b(?:fy|financial\s+year)\s*({_YEAR_TOKEN})\s*[-–/]\s*({_YEAR_TOKEN}|\d{{2}})\b"
)


def is_historical_query(query: str) -> bool:
    return bool(_HISTORICAL_RE.search(query or ""))


def is_current_fact_query(query: str) -> bool:
    """True for 'who is CEO / current CEO / coo?' style leadership asks.

    FIX: this used to fire on ANY query containing a bare modifier word like
    "current", "now", "today", or "latest" — even for completely unrelated
    questions such as "what is the current guarantee fee". That silently
    switched retrieval ranking to org-page/date-recency bias (via
    recency_sort_key) and relaxed the grounding-gate threshold (via
    apply_grounding_gate's prefer_current branch) for questions that had
    nothing to do with leadership. A leadership/role term must now actually
    be present. Bare role shorthand ("ceo?", "coo?") still works exactly as
    before, since normalize_user_query() expands those to "who is the X of
    NCGTC" before this ever runs.
    """
    q = query or ""
    if not q.strip():
        return False
    if is_historical_query(q):
        return False
    return bool(_LEADERSHIP_RE.search(q))


def _safe_date(y: int, m: int, d: int = 1) -> date | None:
    try:
        if y < 1990 or y > 2100:
            return None
        return date(y, m, min(max(d, 1), 28))
    except ValueError:
        return None


def extract_content_dates(text: str) -> list[date]:
    """Parse likely document/event dates from chunk text (newest matters most)."""
    raw = text or ""
    found: list[date] = []

    for m in _AS_ON_RE.finditer(raw):
        mon = _MONTHS.get(m.group(1).lower())
        if mon:
            dt = _safe_date(int(m.group(2)), mon, 1)
            if dt:
                found.append(dt)

    for m in _DATE_COLON_RE.finditer(raw):
        mon = _MONTHS.get(m.group(1).lower())
        if mon:
            dt = _safe_date(int(m.group(3)), mon, int(m.group(2)))
            if dt:
                found.append(dt)

    for m in _LONG_DATE_RE.finditer(raw):
        mon = _MONTHS.get(m.group(1).lower())
        if mon:
            dt = _safe_date(int(m.group(3)), mon, int(m.group(2)))
            if dt:
                found.append(dt)

    for m in _FY_RE.finditer(raw):
        y2 = m.group(2)
        end_y = int(y2) if len(y2) == 4 else 2000 + int(y2)
        dt = _safe_date(end_y, 3, 31)  # FY often ends March
        if dt:
            found.append(dt)

    # Weak signal: bare years (prefer max later)
    if not found:
        for m in _YEAR_RE.finditer(raw):
            dt = _safe_date(int(m.group(1)), 6, 30)
            if dt:
                found.append(dt)

    return found


def best_content_date(text: str, metadata: dict[str, Any] | None = None) -> date | None:
    dates = extract_content_dates(text)
    meta = metadata or {}
    # Prefer explicit content dates over crawl scrape time.
    if dates:
        return max(dates)
    # Do NOT use scraped_at — crawl day is the same for old and new PDFs and
    # incorrectly makes 2018 appointment notices look current.
    for key in ("document_date", "published_at", "uploaded_at"):
        raw = str(meta.get(key) or "").strip()
        if not raw:
            continue
        try:
            # ISO or date prefix
            return datetime.fromisoformat(raw.replace("Z", "+00:00")).date()
        except ValueError:
            pass
        # FIX: the old fallback here only ever handled a bare-year match —
        # a "Month D, YYYY" string (e.g. "March 15, 2024") matched
        # _LONG_DATE_RE but was then silently discarded because the code
        # checked `if m.re is _YEAR_RE` and never built a date from the
        # long-date groups at all. Both forms are handled now.
        m_long = _LONG_DATE_RE.search(raw)
        if m_long:
            mon = _MONTHS.get(m_long.group(1).lower())
            if mon:
                dt = _safe_date(int(m_long.group(3)), mon, int(m_long.group(2)))
                if dt:
                    return dt
        m_year = _YEAR_RE.search(raw)
        if m_year:
            dt = _safe_date(int(m_year.group(1)), 6, 30)
            if dt:
                return dt
    return None


def is_org_page_chunk(title: str, url: str = "", metadata: dict[str, Any] | None = None) -> bool:
    meta = metadata or {}
    blob = " ".join(
        [
            title or "",
            url or "",
            str(meta.get("source_url") or ""),
            str(meta.get("source_type") or ""),
        ]
    )
    if _ORG_PAGE_RE.search(blob):
        return True
    st = str(meta.get("source_type") or "").lower()
    # NOTE: these exact source_type strings depend on what ingestion/*.py
    # actually writes into chunk metadata — verify against that pipeline if
    # this stops matching after a crawler change.
    return st in {"html_page", "webpage", "web_page", "page"} and bool(
        re.search(r"(?i)board|management|ceo|organization|organisation", blob)
    )


def recency_sort_key(
    *,
    score: float,
    content: str,
    title: str,
    url: str = "",
    metadata: dict[str, Any] | None = None,
    prefer_current: bool = True,
    role_boost: float = 0.0,
) -> tuple:
    """
    Sort key for current-fact ranking (smaller is better):
    (org_penalty, -date_ord, -role_boost, -score).
    """
    meta = metadata or {}
    org = is_org_page_chunk(title, url, meta)
    org_penalty = 0 if org else 1
    dt = best_content_date(content, meta)
    if dt:
        date_ord = dt.toordinal()
    elif org:
        # Live Board / Management pages without an explicit date are current.
        date_ord = date.today().toordinal()
    else:
        # Unknown-dated PDFs sort as old so dated newer material wins.
        date_ord = date(2000, 1, 1).toordinal()
    if prefer_current:
        return (org_penalty, -date_ord, -float(role_boost), -float(score))
    return (0, -float(score), -date_ord)


# ---------------------------------------------------------------------------
# Role-specific boosting — data-driven so adding a role means adding a row,
# not a new if/elif branch.
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class RoleSpec:
    key: str
    query_re: re.Pattern[str]
    # (content pattern, weight) pairs — weights sum, so a chunk confirming
    # the role in more than one way (e.g. both "CEO, NCGTC" and "Chief
    # Executive Officer") scores higher than a single loose mention.
    content_patterns: tuple[tuple[re.Pattern[str], float], ...]
    expansions: tuple[str, ...] = ()
    cross_role_penalty: float = 0.3
    suppressed_by: tuple[str, ...] = ()


_ROLE_SPECS: tuple[RoleSpec, ...] = (
    RoleSpec(
        "coo",
        _alt(_ROLE_TERM_GROUPS["coo"]),
        ((re.compile(r"(?i)\bChief\s+Operating\s+Officer\b|\bCOO\b"), 0.45),),
        expansions=(
            "Chief Operating Officer COO NCGTC",
            "NCGTC Management Team Chief Operating Officer",
        ),
    ),
    RoleSpec(
        "cfo",
        _alt(_ROLE_TERM_GROUPS["cfo"]),
        ((re.compile(r"(?i)\bChief\s+Financial\s+Officer\b|\bCFO\b"), 0.45),),
        expansions=(
            "Chief Financial Officer CFO NCGTC",
            "NCGTC Management Team CFO",
        ),
    ),
    RoleSpec(
        "cs",
        _alt(_ROLE_TERM_GROUPS["cs"]),
        ((re.compile(r"(?i)\bCompany\s+Secretary\b"), 0.45),),
        expansions=(
            "Company Secretary NCGTC",
            "NCGTC Management Team Company Secretary",
        ),
    ),
    RoleSpec(
        "chairman",
        _alt(_ROLE_TERM_GROUPS["chairman"]),
        ((re.compile(r"(?i)\bChairman\b|\bChairperson\b|\bNon-Executive\s+Chair"), 0.4),),
        expansions=("Board of Directors NCGTC Chairman",),
    ),
    RoleSpec(
        "md",
        _alt(_ROLE_TERM_GROUPS["md"]),
        ((re.compile(r"(?i)\bManaging\s+Director\b"), 0.4),),
        expansions=("Managing Director NCGTC",),
        suppressed_by=("ceo",),
    ),
    RoleSpec(
        "ceo",
        _alt(_ROLE_TERM_GROUPS["ceo"]),
        (
            (re.compile(r"(?i)\bCEO,?\s*NCGTC\b|\bCEO\s+of\s+NCGTC\b"), 0.25),
            (re.compile(r"(?i)\bChief\s+Executive\s+Officer\b"), 0.2),
        ),
        expansions=(
            "CEO, NCGTC",
            "CEO, NCGTC Board of Directors",
            "Chief Executive Officer NCGTC",
            "SHRI CEO, NCGTC",
        ),
        cross_role_penalty=0.35,
    ),
)
_ROLE_BY_KEY = {s.key: s for s in _ROLE_SPECS}

_NAME_WINDOW = 60
# Case-SENSITIVE on purpose: looking for a Title-Case "First Last" shape.
_PROPER_NAME_RE = re.compile(r"\b[A-Z][a-zA-Z.]{1,20}\s+[A-Z][a-zA-Z.]{1,20}\b")
_TITLE_STOPWORDS = {
    "chief",
    "executive",
    "operating",
    "financial",
    "officer",
    "managing",
    "director",
    "company",
    "secretary",
    "board",
    "directors",
    "management",
    "team",
    "whole",
    "time",
    "non",
    "chairman",
    "chairperson",
    "ncgtc",
    "national",
    "credit",
    "guarantee",
    "trustee",
    "shri",
    "smt",
    "mrs",
    "mr",
    "ms",
    "dr",
}


def _looks_like_person_name(match: re.Match[str]) -> bool:
    # A two-capitalized-word match where BOTH words are role/org vocabulary
    # (e.g. "Chief Executive", "Managing Director") is the title, not a
    # person's name — only count it as a name if at least one word isn't.
    words = [w.strip(".").lower() for w in match.group(0).split()]
    return not all(w in _TITLE_STOPWORDS for w in words)


def _has_name_near_role(
    blob: str, content_patterns: tuple[tuple[re.Pattern[str], float], ...]
) -> bool:
    """Generic bio-signal: a person's name sits near the role mention.

    Works regardless of honorific (Shri/Mr/Dr/Smt/none) or word order —
    more robust than hardcoding one exact phrase like "SHRI <Name> CEO".
    """
    for pattern, _weight in content_patterns:
        for m in pattern.finditer(blob):
            start = max(0, m.start() - _NAME_WINDOW)
            end = min(len(blob), m.end() + _NAME_WINDOW)
            window = blob[start:end]
            for name_match in _PROPER_NAME_RE.finditer(window):
                if _looks_like_person_name(name_match):
                    return True
    return False


def _detect_asked_role(q: str) -> RoleSpec | None:
    matched = [s for s in _ROLE_SPECS if s.query_re.search(q)]
    if not matched:
        return None
    matched_keys = {s.key for s in matched}
    for spec in matched:
        if any(sup in matched_keys for sup in spec.suppressed_by):
            continue
        return spec
    return matched[0]


def ceo_role_boost(query: str, content: str, title: str = "") -> float:
    """
    Prefer chunks that match the leadership role the user asked about.
    Demote off-role bios (e.g. COO pages when the ask is CEO).

    Data-driven via _ROLE_SPECS — to support a new role, add one RoleSpec
    entry; no new branches needed here.
    """
    q = (query or "").lower()
    if not q:
        return 0.0
    spec = _detect_asked_role(q)
    if spec is None:
        return 0.0

    blob = f"{title}\n{content}"
    boost = sum(w for pattern, w in spec.content_patterns if pattern.search(blob))

    if boost > 0 and _has_name_near_role(blob, spec.content_patterns):
        boost += 0.15

    if boost <= 0:
        # Cross-role confusion guard: content clearly names a *different*
        # role but never mentions the one asked about — likely the wrong
        # person's bio, demote it so it doesn't outrank the correct page.
        # (Generalizes what used to be a CEO-only and COO-only special case
        # to every role in the table.)
        for other in _ROLE_SPECS:
            if other.key == spec.key:
                continue
            if any(p.search(blob) for p, _w in other.content_patterns):
                boost -= spec.cross_role_penalty
                break

    return boost


def leadership_expanded_queries(query: str) -> list[str]:
    """Extra retrieval queries so live Board/Management bios enter the candidate pool."""
    if not is_current_fact_query(query):
        return []
    q = (query or "").lower()
    seen = {(query or "").strip().lower()}
    out: list[str] = []
    matched_keys = {s.key for s in _ROLE_SPECS if s.query_re.search(q)}
    for spec in _ROLE_SPECS:
        if spec.key not in matched_keys:
            continue
        if any(sup in matched_keys for sup in spec.suppressed_by):
            continue
        for e in spec.expansions:
            key = e.lower()
            if key not in seen:
                seen.add(key)
                out.append(e)
    return out


def requested_year(query: str) -> int | None:
    m = _YEAR_RE.search(query or "")
    return int(m.group(1)) if m else None


def is_leadership_chunk(content: str, title: str = "") -> bool:
    return bool(_LEADERSHIP_RE.search(content or "") or _LEADERSHIP_RE.search(title or ""))


def _months_before(d: date, months: int) -> date:
    """Return the date `months` calendar months before d (day clamped to 28).

    Replaces a fragile while-loop that only happened to be correct for the
    one max_age_years=2.5 value it was ever called with; this version is
    correct for any month count.
    """
    total = d.year * 12 + (d.month - 1) - months
    y, m = divmod(total, 12)
    return date(y, m + 1, min(d.day, 28))


def filter_stale_leadership_chunks(
    chunks: list[Any],
    *,
    max_age_years: float = 2.5,
) -> list[Any]:
    """
    For current-fact ranking: if newer dated leadership material exists,
    drop older leadership appointment/AGM chunks that would contradict it.
    Non-leadership chunks are kept. Never returns empty if input was non-empty
    and at least one leadership chunk survives; otherwise returns input.
    """
    if not chunks or len(chunks) < 2:
        return chunks

    leadership = [
        c
        for c in chunks
        if is_leadership_chunk(getattr(c, "content", "") or "", getattr(c, "title", "") or "")
    ]
    if len(leadership) < 2:
        return chunks

    dated: list[tuple[Any, date]] = []
    has_current_org = False
    for c in leadership:
        meta = getattr(c, "metadata", None) or {}
        content = getattr(c, "content", "") or ""
        title = getattr(c, "title", "") or ""
        url = getattr(c, "url", "") or ""
        dt = best_content_date(content, meta)
        if dt:
            dated.append((c, dt))
        elif is_org_page_chunk(title, url, meta):
            has_current_org = True

    if not dated and not has_current_org:
        return chunks

    # Live Board/Management pages count as "today" so older dated PDFs
    # (2018 appointments, 2022 circulars) do not compete as current truth.
    newest = date.today() if has_current_org else max(d for _, d in dated)
    cutoff = _months_before(newest, round(max_age_years * 12))

    keep_leadership: set[int] = set()
    org_ceo_present = any(
        is_org_page_chunk(
            getattr(c, "title", "") or "",
            getattr(c, "url", "") or "",
            getattr(c, "metadata", None) or {},
        )
        and re.search(
            r"(?i)\bCEO,?\s*NCGTC\b|\bCEO\s+of\s+NCGTC\b|\bChief\s+Executive\s+Offic",
            getattr(c, "content", "") or "",
        )
        for c in leadership
    )

    for c in leadership:
        meta = getattr(c, "metadata", None) or {}
        content = getattr(c, "content", "") or ""
        title = getattr(c, "title", "") or ""
        url = getattr(c, "url", "") or ""
        dt = best_content_date(content, meta)
        is_org = is_org_page_chunk(title, url, meta)
        if is_org:
            keep_leadership.add(id(c))
            continue
        # When the live Board/CEO pages name a CEO, do not also feed older
        # appointment PDFs / salary annexures that list a different person.
        if org_ceo_present:
            continue
        if dt is None:
            continue
        if dt >= cutoff:
            keep_leadership.add(id(c))

    if not keep_leadership:
        if dated:
            newest_chunk = max(dated, key=lambda x: x[1])[0]
            keep_leadership.add(id(newest_chunk))
        else:
            return chunks

    out: list[Any] = []
    for c in chunks:
        if c in leadership and id(c) not in keep_leadership:
            continue
        out.append(c)
    return out if out else chunks


def historical_year_sort_key(
    *,
    score: float,
    content: str,
    title: str,
    metadata: dict[str, Any] | None,
    year: int | None,
) -> tuple:
    """Prefer chunks whose content date/year matches the requested historical year."""
    meta = metadata or {}
    blob = f"{title}\n{content}"
    dt = best_content_date(content, meta)
    year_hit = 0
    if year:
        if dt and dt.year == year:
            year_hit = 0
        elif re.search(rf"\b{year}\b", blob):
            year_hit = 1
        else:
            year_hit = 3
        # Demote live undated org pages for historical asks — they reflect
        # the current org chart, not the era the user is asking about.
        if dt is None and is_org_page_chunk(title, "", meta):
            year_hit = 4
    return (year_hit, -float(score))


# ---------------------------------------------------------------------------
# Current-scheme recency (ECLGS 5.0 vs COVID ECLGS, dated guidelines)
# ---------------------------------------------------------------------------

_CURRENT_SCHEME_MARKER_RE = re.compile(
    r"(?is)("
    r"eclgs\s*5\.0|eclgs5|"
    r"operational\s+guidelines.{0,60}2026|"
    r"as\s+on\s+31\s*(st)?\s*march\s*2026|"
    r"31\.03\.2026|"
    r"08\.05\.2026|"
    r"updated\s+as\s+on|"
    r"date of commencement.{0,40}08\.05\.2026"
    r")"
)
_STALE_COVID_ECLGS_RE = re.compile(
    r"(?is)("
    r"covid\s*2019|wake of covid|"
    r"29/02/2020|29\s*february\s*2020|"
    r"closed for issue of guarantees"
    r")"
)
_COVID_ECLGS_ASK_RE = re.compile(
    r"(?is)\b(covid|lockdown|29\s*feb|29/02/2020|february\s*2020)\b"
)
_SCHEME_FACT_RE = re.compile(
    r"(?is)\b("
    r"eclgs|cgss|cgfsi|cgssi|cgfmu|mudra|"
    r"list\s+of\s+(products?|schemes?)|what\s+schemes?|which\s+schemes?|"
    r"all\s+schemes?|credit\s+guarantee\s+(products?|schemes?)|"
    r"what\s+credit\s+guarantee|"
    r"guarantee\s+fee|lock[\s-]?in|eligibility|guarantee\s+cover|"
    r"operational\s+guidelines|cut[\s-]?off|"
    r"revenue|income|corpus|financial\s+overview|"
    r"cumulative\s+guarantees?|trust\s+corpus|balance\s+sheet"
    r")\b"
)
_ECLGS_ASK_RE = re.compile(r"(?is)\beclgs\b")


def is_covid_eclgs_query(query: str) -> bool:
    q = query or ""
    return bool(_ECLGS_ASK_RE.search(q) and _COVID_ECLGS_ASK_RE.search(q))


def is_current_scheme_query(query: str) -> bool:
    """True for current scheme-rule asks (fees, cover, ECLGS 5.0), not leadership."""
    q = query or ""
    if not q.strip() or is_historical_query(q) or is_covid_eclgs_query(q):
        return False
    if is_current_fact_query(q):
        return False
    return bool(_SCHEME_FACT_RE.search(q))


def current_scheme_boost(
    query: str,
    content: str,
    title: str = "",
    url: str = "",
) -> float:
    """Boost ECLGS 5.0 / 2026-dated guidelines; demote COVID-era ECLGS on current asks."""
    if not is_current_scheme_query(query):
        return 0.0
    blob = f"{title}\n{url}\n{content}"
    boost = 0.0
    url_l = (url or "").lower()
    q = (query or "").lower()
    if re.search(
        r"(?i)\b(list\s+of\s+(products?|schemes?)|what\s+(credit\s+guarantee\s+)?(products?|schemes?)|"
        r"which\s+(products?|schemes?)|all\s+schemes?|credit\s+guarantee\s+products?)\b",
        q,
    ):
        if (
            "/en/curated/all-schemes-overview" in url_l
            or url_l.rstrip("/").endswith("/en/products")
        ):
            boost += 0.65
        elif "/product-details/" in url_l and "/en/curated/" not in url_l:
            boost -= 0.15
    if re.search(
        r"(?i)\b(revenue|income|corpus|cumulative\s+guarantees?|financial)\b", q
    ):
        if (
            "/en/curated/revenue-financial-overview" in url_l
            or "annual-report-fy-2024-25" in url_l
        ):
            boost += 0.6
        else:
            boost -= 0.2
    if "eclgs" in q:
        if "/product-details/eclgs5/" in url_l or "/curated/eclgs-5" in url_l:
            boost += 0.55
        elif "/product-details/eclgs/" in url_l and "eclgs5" not in url_l:
            boost -= 0.5
        if _STALE_COVID_ECLGS_RE.search(blob) and not _CURRENT_SCHEME_MARKER_RE.search(blob):
            boost -= 0.35
    if _CURRENT_SCHEME_MARKER_RE.search(blob):
        boost += 0.4
    if "/en/curated/" in url_l:
        boost += 0.12
    return boost


def scheme_recency_sort_key(
    *,
    score: float,
    content: str,
    title: str,
    url: str = "",
    query: str = "",
) -> tuple:
    boost = current_scheme_boost(query, content, title, url)
    dt = best_content_date(content, None)
    date_ord = dt.toordinal() if dt else date(2000, 1, 1).toordinal()
    return (-boost, -date_ord, -float(score))