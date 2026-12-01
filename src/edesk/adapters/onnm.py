from __future__ import annotations

import re
from datetime import datetime, time
from urllib.parse import urljoin
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup, Tag
from dateutil import parser

from edesk.dedupe import stable_hash
from edesk.models import Notice, SourceConfig
from edesk.normalize import normalize_text


ONNM_AGENDA = "Aktuální nabídka prodeje nemovitého majetku ONNM"


def parse_onnm_html(source: SourceConfig, payload: str) -> list[Notice]:
    """Parse ONNM real-estate offer listing pages."""
    soup = BeautifulSoup(payload, "html.parser")
    notices: list[Notice] = []
    seen_urls: set[str] = set()

    for article in soup.select(".paragraph--type--list article"):
        link = article.select_one(".detail h3 a[href], h3 a[href]")
        if link is None:
            continue

        notice_url = urljoin(source.landing_url, str(link.get("href") or ""))
        title = normalize_text(link.get_text(" ", strip=True))
        if not title or not notice_url or notice_url in seen_urls:
            continue

        seen_urls.add(notice_url)
        identifier = normalize_text(_text(article.select_one("li.identifier")))
        published_text = normalize_text(_text(article.select_one("li.date")))
        published_at = _parse_czech_date(published_text, source.timezone)
        raw_hash = stable_hash(source.source_id, notice_url, title, identifier, published_text)

        notices.append(
            Notice(
                source_id=source.source_id,
                source_name=source.name,
                title=title,
                notice_url=notice_url,
                published_at=published_at,
                valid_until=None,
                agenda=ONNM_AGENDA,
                document_urls=(),
                raw_hash=raw_hash,
            )
        )

    return notices


def _parse_czech_date(value: str, timezone: str) -> datetime | None:
    match = re.search(r"\d{1,2}\.\s*\d{1,2}\.\s*\d{4}", value)
    if not match:
        return None
    parsed = parser.parse(match.group(0), dayfirst=True)
    return datetime.combine(parsed.date(), time.min, tzinfo=ZoneInfo(timezone))


def _text(value: Tag | None) -> str:
    if value is None:
        return ""
    return value.get_text(" ", strip=True)
