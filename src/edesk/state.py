from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from edesk.dedupe import notice_id
from edesk.models import Notice, NoticeChange


SEEN_FIELDS = [
    "notice_id",
    "source_id",
    "notice_url",
    "title",
    "published_at",
    "valid_until",
    "raw_hash",
    "first_seen_at",
    "last_seen_at",
]

DELTA_FIELDS = ["change_type", *SEEN_FIELDS, "document_urls"]


@dataclass(frozen=True)
class SeenNotice:
    notice_id: str
    source_id: str
    notice_url: str
    title: str
    published_at: str
    valid_until: str
    raw_hash: str
    first_seen_at: str
    last_seen_at: str


def load_seen(path: str | Path) -> dict[str, SeenNotice]:
    file_path = Path(path)
    if not file_path.exists():
        return {}
    with file_path.open("r", encoding="utf-8", newline="") as handle:
        return {
            row["notice_id"]: SeenNotice(**{field: row.get(field, "") for field in SEEN_FIELDS})
            for row in csv.DictReader(handle)
        }


def diff_notices(notices: list[Notice], seen: dict[str, SeenNotice], now: datetime | None = None) -> list[NoticeChange]:
    timestamp = (now or datetime.now(UTC)).isoformat()
    changes: list[NoticeChange] = []
    for notice in notices:
        identifier = notice_id(notice)
        previous = seen.get(identifier)
        if previous is None:
            changes.append(NoticeChange("new", notice, identifier))
            continue
        if previous.raw_hash != (notice.raw_hash or ""):
            changes.append(NoticeChange("changed", notice, identifier))
    _ = timestamp
    return changes


def merge_seen(
    notices: list[Notice],
    seen: dict[str, SeenNotice],
    now: datetime | None = None,
) -> dict[str, SeenNotice]:
    timestamp = (now or datetime.now(UTC)).isoformat()
    merged = dict(seen)
    for notice in notices:
        identifier = notice_id(notice)
        previous = merged.get(identifier)
        merged[identifier] = SeenNotice(
            notice_id=identifier,
            source_id=notice.source_id,
            notice_url=notice.notice_url,
            title=notice.title,
            published_at=_datetime_to_text(notice.published_at),
            valid_until=_datetime_to_text(notice.valid_until),
            raw_hash=notice.raw_hash or "",
            first_seen_at=previous.first_seen_at if previous else timestamp,
            last_seen_at=timestamp,
        )
    return merged


def write_seen(path: str | Path, seen: dict[str, SeenNotice]) -> None:
    file_path = Path(path)
    file_path.parent.mkdir(parents=True, exist_ok=True)
    with file_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=SEEN_FIELDS, lineterminator="\n")
        writer.writeheader()
        for item in sorted(seen.values(), key=lambda row: (row.source_id, row.notice_id)):
            writer.writerow(item.__dict__)


def write_delta(path: str | Path, changes: list[NoticeChange], seen: dict[str, SeenNotice]) -> None:
    file_path = Path(path)
    file_path.parent.mkdir(parents=True, exist_ok=True)
    with file_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=DELTA_FIELDS, lineterminator="\n")
        writer.writeheader()
        for change in changes:
            row = _notice_row(change.notice, change.notice_id, seen.get(change.notice_id), change.change_type)
            writer.writerow(row)


def _notice_row(
    notice: Notice,
    identifier: str,
    previous: SeenNotice | None,
    change_type: str,
) -> dict[str, str]:
    now = datetime.now(UTC).isoformat()
    return {
        "change_type": change_type,
        "notice_id": identifier,
        "source_id": notice.source_id,
        "notice_url": notice.notice_url,
        "title": notice.title,
        "published_at": _datetime_to_text(notice.published_at),
        "valid_until": _datetime_to_text(notice.valid_until),
        "raw_hash": notice.raw_hash or "",
        "first_seen_at": previous.first_seen_at if previous else now,
        "last_seen_at": now,
        "document_urls": "|".join(notice.document_urls),
    }


def _datetime_to_text(value: datetime | None) -> str:
    return value.isoformat() if value else ""
