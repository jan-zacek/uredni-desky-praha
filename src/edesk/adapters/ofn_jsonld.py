from __future__ import annotations

import json
import re
from datetime import datetime, time
from typing import Any
from zoneinfo import ZoneInfo

from dateutil import parser

from edesk.dedupe import stable_hash
from edesk.models import Notice, SourceConfig
from edesk.normalize import normalize_text


def parse_ofn_jsonld(source: SourceConfig, payload: dict) -> list[Notice]:
    """Parse OFN-style JSON-LD official-board data into normalized notices."""
    items = _find_notice_items(payload)
    return [_parse_item(source, item) for item in items]


def _find_notice_items(payload: dict[str, Any]) -> list[dict[str, Any]]:
    for key in ("informace", "@graph", "items"):
        value = payload.get(key)
        if isinstance(value, list):
            return [item for item in value if isinstance(item, dict)]
    if _looks_like_notice(payload):
        return [payload]
    return []


def _parse_item(source: SourceConfig, item: dict[str, Any]) -> Notice:
    notice_url = _first_string(item.get("url")) or _first_string(item.get("iri"))
    title = _localized_text(item.get("název") or item.get("nazev") or item.get("title"))
    published_at = _parse_datetime(item.get("vyvěšení") or item.get("vyveseni") or item.get("published"), source.timezone)
    valid_until = _parse_datetime(item.get("relevantní_do") or item.get("relevantni_do") or item.get("validUntil"), source.timezone)
    agenda = _localized_text(item.get("agenda") or item.get("Agenda") or item.get("odbor"))
    document_urls = tuple(_extract_document_urls(item, notice_url))
    raw_hash = stable_hash(json.dumps(item, ensure_ascii=False, sort_keys=True))
    return Notice(
        source_id=source.source_id,
        source_name=source.name,
        title=normalize_text(title),
        notice_url=normalize_text(notice_url),
        published_at=published_at,
        valid_until=valid_until,
        agenda=normalize_text(agenda) or None,
        document_urls=document_urls,
        raw_hash=raw_hash,
    )


def _localized_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        for key in ("cs", "cz", "@value", "value", "text", "název", "nazev"):
            if key in value:
                return _localized_text(value[key])
        for nested in value.values():
            text = _localized_text(nested)
            if text:
                return text
    if isinstance(value, list):
        return " ".join(filter(None, (_localized_text(item) for item in value)))
    return str(value)


def _parse_datetime(value: Any, timezone: str) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, dict):
        for key in ("datum", "date", "dateTime", "@value"):
            if key in value:
                return _parse_datetime(value[key], timezone)
        return None
    if isinstance(value, list):
        for item in value:
            parsed = _parse_datetime(item, timezone)
            if parsed:
                return parsed
        return None
    text = str(value).strip()
    if not text:
        return None
    parsed = (
        datetime.fromisoformat(text.replace("Z", "+00:00"))
        if re.match(r"^\d{4}-\d{2}-\d{2}(?:$|[T ])", text)
        else parser.parse(text, dayfirst=True)
    )
    if parsed.tzinfo is None:
        tz = ZoneInfo(timezone)
        if len(text) <= 10:
            parsed = datetime.combine(parsed.date(), time.min, tzinfo=tz)
        else:
            parsed = parsed.replace(tzinfo=tz)
    return parsed


def _extract_document_urls(item: dict[str, Any], notice_url: str) -> list[str]:
    urls: list[str] = []
    document_keys = ("dokument", "dokumenty", "příloha", "priloha", "soubor", "file")
    for key, value in item.items():
        if any(fragment in key.casefold() for fragment in document_keys):
            urls.extend(_collect_urls(value))
    seen = set()
    result = []
    for url in urls:
        if url and url != notice_url and url not in seen:
            seen.add(url)
            result.append(url)
    return result


def _collect_urls(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [value] if value.startswith(("http://", "https://")) else []
    if isinstance(value, dict):
        urls: list[str] = []
        for nested in value.values():
            urls.extend(_collect_urls(nested))
        return urls
    if isinstance(value, list):
        urls = []
        for item in value:
            urls.extend(_collect_urls(item))
        return urls
    return []


def _first_string(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        for item in value:
            text = _first_string(item)
            if text:
                return text
    if isinstance(value, dict):
        for key in ("@id", "id", "url", "iri"):
            text = _first_string(value.get(key))
            if text:
                return text
    return str(value)


def _looks_like_notice(payload: dict[str, Any]) -> bool:
    return any(key in payload for key in ("url", "iri")) and any(key in payload for key in ("název", "nazev", "title"))
