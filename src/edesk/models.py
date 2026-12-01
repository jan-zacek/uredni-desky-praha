from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import Any


class ConfigStatus(StrEnum):
    ACTIVE = "active"
    PAUSED = "paused"
    EXPERIMENTAL = "experimental"
    RETIRED = "retired"
    BROKEN = "broken"


class RuntimeState(StrEnum):
    SUCCESS = "success"
    FAILED = "failed"
    SUSPECT = "suspect"
    SKIPPED = "skipped"


class AdapterKind(StrEnum):
    OFN_JSONLD = "ofn_jsonld"
    RSS = "rss"
    HTML = "html"
    ONNM_HTML = "onnm_html"


class RetentionClass(StrEnum):
    PERMANENT = "permanent"
    RETENTION_90D = "retention_90d"
    METADATA_ONLY = "metadata_only"


class AttachmentMode(StrEnum):
    METADATA_ONLY = "metadata_only"
    PRIORITY = "priority"
    ALL = "all"


@dataclass(frozen=True)
class SourceConfig:
    source_id: str
    name: str
    enabled: bool
    config_status: ConfigStatus
    adapter: AdapterKind
    landing_url: str
    data_url: str | None
    encoding: str
    timezone: str
    timeout_seconds: int
    ssl_verify: bool
    min_expected_notices: int
    attachment_mode: AttachmentMode = AttachmentMode.PRIORITY
    notes: str = ""
    disabled_reason: str | None = None


@dataclass(frozen=True)
class Notice:
    source_id: str
    source_name: str
    title: str
    notice_url: str
    published_at: datetime | None = None
    valid_until: datetime | None = None
    agenda: str | None = None
    document_urls: tuple[str, ...] = field(default_factory=tuple)
    raw_hash: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "source_id": self.source_id,
            "source_name": self.source_name,
            "title": self.title,
            "notice_url": self.notice_url,
            "published_at": self.published_at.isoformat() if self.published_at else None,
            "valid_until": self.valid_until.isoformat() if self.valid_until else None,
            "agenda": self.agenda,
            "document_urls": list(self.document_urls),
            "raw_hash": self.raw_hash,
        }


@dataclass(frozen=True)
class NoticeChange:
    change_type: str
    notice: Notice
    notice_id: str


@dataclass(frozen=True)
class AlertDecision:
    is_alert: bool
    is_urgent: bool
    matched_transaction_terms: tuple[str, ...] = ()
    matched_real_estate_terms: tuple[str, ...] = ()
