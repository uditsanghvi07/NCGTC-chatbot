"""Recency helpers — prefer up-to-date facts for 'current' questions."""

from __future__ import annotations

import re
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

# Live org pages should beat old appointment circulars / AGM notices.
_ORG_PAGE_RE = re.compile(
    r"(?i)("
    r"board\s*of\s*directors|boardofdirectors|"
    r"management\s*team|managementteam|"
    r"ceomessage|ceo'?s?\s*message|"
    r"organization|organisation|directory|"
    r"about\s+us|leadership"
    r")"
)

_CURRENT_FACT_RE = re.compile(
    r"(?is)\b("
    r"who\s+is|who'?s|"
    r"current|present|now|today|latest|up\s*to\s*date|"
    r"new\s+ceo|new\s+chairman|new\s+md|new\s+coo|"
    r"chief\s+executive|chief\s+operating|chief\s+financial|"
    r"company\s+secretary|management\s+team|board\s+of\s+directors|"
    r"ceo\s+of|coo\s+of|cfo\s+of|chairman\s+of|director\s+of|"
    r"whole[-\s]?time\s+director|managing\s+director|"
    r"head\s+of\s+ncgtc|leadership|"
    r"ceo|coo|cfo|cto|cio|cro|md|cs|"
    r"chairman|chairperson"
    r")\b"
)

_HISTORICAL_RE = re.compile(
    r"(?is)\b("
    r"who\s+was|former|previous|earlier|then|"
    r"in\s+(20\d{2}|19\d{2})|during\s+(20\d{2}|19\d{2})|"
    r"as\s+of\s+(20\d{2}|19\d{2}|january|february|march|april|may|june|"
    r"july|august|september|october|november|december)|"
    r"appointed\s+in|before\s+20\d{2}|until\s+20\d{2}"
    r")\b"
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
_FY_RE = re.compile(r"(?i)\b(?:fy|financial\s+year)\s*(20\d{2})\s*[-–/]\s*(20\d{2}|\d{2})\b")
_YEAR_RE = re.compile(r"\b(20[12]\d)\b")


def is_historical_query(query: str) -> bool:
    return bool(_HISTORICAL_RE.search(query or ""))


def is_current_fact_query(query: str) -> bool:
    """True for 'who is CEO / current / new CEO' style asks (not historical)."""
    q = query or ""
    if not q.strip():
        return False
    if is_historical_query(q):
        return False
    return bool(_CURRENT_FACT_RE.search(q))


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
            m = _LONG_DATE_RE.search(raw) or _YEAR_RE.search(raw)
            if m and m.lastindex and m.lastindex >= 1:
                try:
                    if m.re is _YEAR_RE:
                        return _safe_date(int(m.group(1)), 6, 30)
                except Exception:
                    pass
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
    return st in {"html_page", "webpage"} and bool(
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


def ceo_role_boost(query: str, content: str, title: str = "") -> float:
    """
    Prefer chunks that match the leadership role the user asked about.
    Demote off-role bios (e.g. COO pages when the ask is CEO).
    """
    q = (query or "").lower()
    blob = f"{title}\n{content}"
    boost = 0.0

    asks_ceo = bool(
        re.search(r"\b(ceo|chief\s+executive|whole[-\s]?time\s+director)\b", q)
    )
    asks_coo = bool(re.search(r"\b(coo|chief\s+operating)\b", q))
    asks_cfo = bool(re.search(r"\b(cfo|chief\s+financial)\b", q))
    asks_cs = bool(re.search(r"\b(company\s+secretary|\bcs\b)\b", q))
    asks_chair = bool(re.search(r"\b(chairman|chairperson)\b", q))
    asks_md = bool(re.search(r"\b(managing\s+director|md)\b", q)) and not asks_ceo

    if asks_coo:
        if re.search(r"(?i)\bChief\s+Operating\s+Officer\b|\b\bCOO\b", blob):
            boost += 0.45
        if re.search(r"(?i)\bCEO,?\s*NCGTC\b|\bChief\s+Executive\b", blob) and not re.search(
            r"(?i)\bCOO\b|\bChief\s+Operating\b", blob
        ):
            boost -= 0.3
        return boost

    if asks_cfo:
        if re.search(r"(?i)\bChief\s+Financial\s+Officer\b|\b\bCFO\b", blob):
            boost += 0.45
        return boost

    if asks_cs:
        if re.search(r"(?i)\bCompany\s+Secretary\b", blob):
            boost += 0.45
        return boost

    if asks_chair:
        if re.search(r"(?i)\bChairman\b|\bChairperson\b|\bNon-Executive\s+Chair", blob):
            boost += 0.4
        return boost

    if asks_md:
        if re.search(r"(?i)\bManaging\s+Director\b", blob):
            boost += 0.4
        return boost

    if not asks_ceo:
        return 0.0

    if re.search(r"(?i)\bCEO,?\s*NCGTC\b|\bCEO\s+of\s+NCGTC\b", blob):
        boost += 0.25
    if re.search(r"(?i)\bChief\s+Executive\s+Offic(?:er|er)\b", blob):
        boost += 0.2
    if re.search(r"(?i)\bSHRI\s+[A-Z][A-Za-z.]+\s+[A-Z][A-Za-z.]+\s+CEO\b", blob):
        boost += 0.15
    # COO-only pages often steal the top slot for 'chief' queries.
    if re.search(r"(?i)\bChief\s+Operating\s+Officer\b|\b\bCOO\b", blob) and not re.search(
        r"(?i)\bChief\s+Executive\b|\b\bCEO\b", blob
    ):
        boost -= 0.35
    return boost


def leadership_expanded_queries(query: str) -> list[str]:
    """Extra retrieval queries so live Board/Management bios enter the candidate pool."""
    if not is_current_fact_query(query):
        return []
    q = (query or "").lower()
    extras: list[str] = []
    if re.search(r"\b(ceo|chief\s+executive|new\s+ceo|current\s+ceo)\b", q):
        extras.extend(
            [
                "CEO, NCGTC",
                "CEO, NCGTC Board of Directors",
                "Chief Executive Officer NCGTC",
                "SHRI CEO, NCGTC",
            ]
        )
    if re.search(r"\b(coo|chief\s+operating)\b", q):
        extras.extend(
            [
                "Chief Operating Officer COO NCGTC",
                "NCGTC Management Team Chief Operating Officer",
            ]
        )
    if re.search(r"\b(cfo|chief\s+financial)\b", q):
        extras.extend(
            [
                "Chief Financial Officer CFO NCGTC",
                "NCGTC Management Team CFO",
            ]
        )
    if re.search(r"\b(company\s+secretary|\bcs\b)\b", q):
        extras.extend(
            [
                "Company Secretary NCGTC",
                "NCGTC Management Team Company Secretary",
            ]
        )
    if re.search(r"\b(chairman|chairperson|board\s+of\s+directors)\b", q):
        extras.append("Board of Directors NCGTC Chairman")
    if re.search(r"\b(managing\s+director|\bmd\b)\b", q) and not re.search(
        r"\b(ceo|chief\s+executive)\b", q
    ):
        extras.append("Managing Director NCGTC")
    # Preserve order, drop dups / identical to original
    seen = {query.strip().lower()}
    out: list[str] = []
    for e in extras:
        key = e.lower()
        if key not in seen:
            seen.add(key)
            out.append(e)
    return out


def requested_year(query: str) -> int | None:
    m = re.search(r"\b(20[12]\d)\b", query or "")
    return int(m.group(1)) if m else None


_LEADERSHIP_RE = re.compile(
    r"(?i)\b("
    r"ceo|coo|cfo|cto|cio|cro|md|"
    r"chief\s+executive|chief\s+operating|chief\s+financial|"
    r"company\s+secretary|whole[-\s]?time\s+director|"
    r"managing\s+director|chairman|chairperson|leadership|"
    r"board\s+of\s+directors|management\s+team"
    r")\b"
)


def is_leadership_chunk(content: str, title: str = "") -> bool:
    return bool(_LEADERSHIP_RE.search(content or "") or _LEADERSHIP_RE.search(title or ""))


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
    try:
        cutoff_y = newest.year - int(max_age_years)
        cutoff_m = newest.month - int(round((max_age_years % 1) * 12))
        while cutoff_m <= 0:
            cutoff_m += 12
            cutoff_y -= 1
        cutoff = date(cutoff_y, cutoff_m, min(newest.day, 28))
    except ValueError:
        cutoff = date(newest.year - 2, newest.month, 1)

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
        # Soft preference for appointment/AGM language in that era.
        if year_hit <= 1 and re.search(
            r"(?i)\b(appointed|whole[-\s]?time|ceo|chief\s+executive)\b", blob
        ):
            year_hit = max(0, year_hit - 0)  # keep
        # Demote live undated org pages for historical asks.
        if dt is None and is_org_page_chunk(title, "", meta):
            year_hit = 4
    return (year_hit, -float(score))
