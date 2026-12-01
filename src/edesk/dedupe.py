from __future__ import annotations

import hashlib
from datetime import datetime

from edesk.models import Notice
from edesk.normalize import canonicalize_url, normalize_title


def stable_hash(*parts: object) -> str:
    material = "\x1f".join("" if part is None else str(part) for part in parts)
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def notice_id(notice: Notice) -> str:
    canonical_notice_url = canonicalize_url(notice.notice_url)
    if canonical_notice_url:
        return stable_hash(notice.source_id, canonical_notice_url)
    return fallback_notice_id(
        notice.source_id,
        notice.title,
        notice.published_at,
        notice.document_urls[0] if notice.document_urls else "",
    )


def fallback_notice_id(
    source_id: str,
    title: str,
    published_at: datetime | None,
    document_url: str | None,
) -> str:
    published = published_at.isoformat() if published_at else ""
    return stable_hash(source_id, normalize_title(title), published, canonicalize_url(document_url))

