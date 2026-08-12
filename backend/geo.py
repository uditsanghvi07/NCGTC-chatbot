"""IP geolocation lookup — swappable via resolve_location(ip)."""

from __future__ import annotations

import logging
import re

import requests

from config import GEO_LOOKUP_TIMEOUT_SEC

logger = logging.getLogger("ncgtc.backend.geo")

_PRIVATE_IP_RE = re.compile(
    r"^(?:"
    r"127\.|10\.|192\.168\.|172\.(?:1[6-9]|2\d|3[0-1])\.|"
    r"::1|localhost|0\.0\.0\.0"
    r")"
)


def _is_non_public_ip(ip: str) -> bool:
    value = (ip or "").strip().lower()
    if not value or value in {"unknown", "testclient"}:
        return True
    # IPv6 unique-local / link-local
    if value.startswith("fc") or value.startswith("fd") or value.startswith("fe80:"):
        return True
    return bool(_PRIVATE_IP_RE.match(value))


def _lookup_ip_api(ip: str | None = None) -> str | None:
    """
    Current MVP provider: ip-api.com (HTTP, free, non-commercial).

    Pass ip=None / empty to resolve the caller's public egress IP
    (useful when the chat client is on localhost / LAN).
    """
    target = (ip or "").strip()
    url = f"http://ip-api.com/json/{target}" if target else "http://ip-api.com/json/"
    resp = requests.get(
        url,
        params={"fields": "status,message,country,regionName,city,query"},
        timeout=GEO_LOOKUP_TIMEOUT_SEC,
    )
    resp.raise_for_status()
    data = resp.json()
    if data.get("status") != "success":
        logger.warning("geo lookup failed for %s: %s", target or "egress", data.get("message"))
        return None
    parts = [data.get("city"), data.get("regionName"), data.get("country")]
    label = ", ".join(p for p in parts if p)
    return label or None


def resolve_location(ip: str) -> str:
    """
    Resolve a client IP to a rough location string (city/region/country).

    Provider-agnostic entrypoint — change the internals without touching callers.
    For loopback/private IPs, fall back to this host's public egress location so
    the admin panel still shows a useful city during local testing or when the
    reverse proxy does not forward X-Forwarded-For.
    """
    cleaned = (ip or "").strip()
    if _is_non_public_ip(cleaned):
        try:
            location = _lookup_ip_api(None)
            if location:
                return location
        except Exception:
            logger.exception("resolve_location egress fallback failed for ip=%s", cleaned)
        return "local/unknown"

    try:
        location = _lookup_ip_api(cleaned)
        if location:
            return location
    except Exception:
        logger.exception("resolve_location failed for ip=%s", cleaned)
    return "unknown"
