from __future__ import annotations

import re
import unicodedata
from urllib.parse import parse_qsl, quote, unquote, urlencode, urlsplit, urlunsplit


TRACKING_PREFIXES = ("utm_",)
TRACKING_PARAMS = {
    "fbclid",
    "gclid",
    "mc_cid",
    "mc_eid",
    "sid",
    "session",
    "sessionid",
    "jsessionid",
    "phpsessid",
}


def normalize_text(value: str | None) -> str:
    if value is None:
        return ""
    normalized = unicodedata.normalize("NFC", value)
    return re.sub(r"\s+", " ", normalized).strip()


def normalize_title(value: str | None) -> str:
    return normalize_text(value).casefold()


def canonicalize_url(url: str | None) -> str:
    if not url:
        return ""

    parts = urlsplit(url.strip())
    scheme = parts.scheme.lower() or "https"
    host = parts.hostname.lower() if parts.hostname else ""
    port = f":{parts.port}" if parts.port else ""
    netloc = f"{host}{port}"

    path = quote(unquote(parts.path or "/"), safe="/%#[]=:;$&()+,!?*@'~")
    if path != "/" and path.endswith("/"):
        path = path.rstrip("/")

    filtered_query = []
    for key, value in parse_qsl(parts.query, keep_blank_values=True):
        key_lower = key.lower()
        if key_lower in TRACKING_PARAMS or any(key_lower.startswith(prefix) for prefix in TRACKING_PREFIXES):
            continue
        filtered_query.append((key, value))
    query = urlencode(sorted(filtered_query), doseq=True)

    return urlunsplit((scheme, netloc, path, query, ""))

