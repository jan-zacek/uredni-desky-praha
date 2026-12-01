from __future__ import annotations

import argparse
import html
import json
from dataclasses import dataclass
from datetime import UTC, datetime, time
from pathlib import Path
from typing import Any, Iterable
from zoneinfo import ZoneInfo

from dateutil import parser

from edesk.dedupe import notice_id, stable_hash
from edesk.models import Notice
from edesk.normalize import canonicalize_url, normalize_text
from edesk.state import SeenNotice, load_seen, write_seen


LEGACY_SOURCE = "powerautomate_excel_2026-0614_edesk_archiv"

SOURCE_ID_BY_NAME = {
    "Hl. m. Praha": "hmp",
    "Praha 1": "p1",
    "Praha 2": "p2",
    "Praha 3": "p3",
    "Praha 4": "p4",
    "Praha 5": "p5",
    "Praha 9": "p9",
    "Praha 10": "p10",
    "Praha 11": "p11",
    "Praha 12": "p12",
    "Praha 15": "p15",
    "Praha 17": "p17",
    "Praha 18": "p18",
    "Praha 20": "p20",
}


@dataclass(frozen=True)
class LegacyNotice:
    notice: Notice
    notice_id: str
    legacy_source: str
    legacy_imported_at: str


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Seed import legacy Power Automate Excelu")
    parser.add_argument("--excel", required=True, help="Cesta k deduplikovanému XLSX souboru")
    parser.add_argument("--legacy-output", default="data/legacy/powerautomate-baseline.jsonl")
    parser.add_argument("--state", default="data/state/seen_notices.csv")
    parser.add_argument("--imported-at", default=None, help="ISO timestamp seedu; výchozí je mtime Excelu")
    parser.add_argument("--timezone", default="Europe/Prague")
    parser.add_argument("--no-state", action="store_true", help="Nevkládat chybějící záznamy do dedup state")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    excel_path = Path(args.excel)
    imported_at = args.imported_at or _file_mtime_utc(excel_path)
    records = list(read_legacy_excel(excel_path, imported_at=imported_at, timezone=args.timezone))
    write_legacy_jsonl(args.legacy_output, records)
    inserted = 0
    skipped_existing = 0
    if not args.no_state:
        inserted, skipped_existing = merge_seen_state(args.state, records)

    summary = {
        "excel": str(excel_path),
        "legacy_output": str(args.legacy_output),
        "records": len(records),
        "state_inserted": inserted,
        "state_skipped_existing": skipped_existing,
        "imported_at": imported_at,
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


def read_legacy_excel(path: str | Path, imported_at: str, timezone: str = "Europe/Prague") -> Iterable[LegacyNotice]:
    try:
        import openpyxl
    except ImportError as exc:  # pragma: no cover - packaging dependency covers this
        raise RuntimeError("Legacy XLSX seed import requires openpyxl") from exc

    workbook = openpyxl.load_workbook(path, read_only=True, data_only=True)
    worksheet = workbook.active
    rows = worksheet.iter_rows(values_only=True)
    headers = [str(value or "").strip() for value in next(rows)]
    indexes = {name: headers.index(name) for name in ("MC", "url", "název", "Agenda", "Dokument", "vyvěšení", "relevantní_do")}
    seen_ids: set[str] = set()

    for row in rows:
        source_name = _cell_text(row, indexes["MC"])
        notice_url = _cell_text(row, indexes["url"])
        title = _cell_text(row, indexes["název"])
        if not source_name or not notice_url or not title:
            continue

        source_id = SOURCE_ID_BY_NAME.get(source_name)
        if not source_id:
            continue

        published_at = _parse_datetime(_cell(row, indexes["vyvěšení"]), timezone)
        valid_until = _parse_datetime(_cell(row, indexes["relevantní_do"]), timezone)
        document_urls = _document_urls(_cell(row, indexes["Dokument"]))
        agenda = _cell_text(row, indexes["Agenda"]) or None
        raw_hash = stable_hash(
            title,
            canonicalize_url(notice_url),
            _datetime_to_text(published_at),
            _datetime_to_text(valid_until),
            agenda,
            "|".join(document_urls),
        )
        notice = Notice(
            source_id=source_id,
            source_name=source_name,
            title=title,
            notice_url=notice_url,
            published_at=published_at,
            valid_until=valid_until,
            agenda=agenda,
            document_urls=document_urls,
            raw_hash=raw_hash,
        )
        identifier = notice_id(notice)
        if identifier in seen_ids:
            continue
        seen_ids.add(identifier)
        yield LegacyNotice(notice, identifier, LEGACY_SOURCE, imported_at)


def write_legacy_jsonl(path: str | Path, records: Iterable[LegacyNotice]) -> None:
    output = Path(path)
    output.parent.mkdir(parents=True, exist_ok=True)
    lines = [json.dumps(_legacy_record(record), ensure_ascii=False, sort_keys=True) for record in records]
    output.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")


def merge_seen_state(path: str | Path, records: Iterable[LegacyNotice]) -> tuple[int, int]:
    state_path = Path(path)
    seen = load_seen(state_path)
    inserted = 0
    skipped_existing = 0
    for record in records:
        if record.notice_id in seen:
            skipped_existing += 1
            continue
        notice = record.notice
        seen[record.notice_id] = SeenNotice(
            notice_id=record.notice_id,
            source_id=notice.source_id,
            notice_url=notice.notice_url,
            title=notice.title,
            published_at=_datetime_to_text(notice.published_at),
            valid_until=_datetime_to_text(notice.valid_until),
            raw_hash=notice.raw_hash or "",
            first_seen_at=record.legacy_imported_at,
            last_seen_at=record.legacy_imported_at,
        )
        inserted += 1
    write_seen(state_path, seen)
    return inserted, skipped_existing


def _legacy_record(record: LegacyNotice) -> dict[str, Any]:
    payload = record.notice.to_dict()
    payload["notice_id"] = record.notice_id
    payload["legacy_source"] = record.legacy_source
    payload["legacy_imported_at"] = record.legacy_imported_at
    return payload


def _cell(row: tuple[Any, ...], index: int) -> Any:
    return row[index] if index < len(row) else None


def _cell_text(row: tuple[Any, ...], index: int) -> str:
    value = _cell(row, index)
    return normalize_text("" if value is None else str(value))


def _document_urls(value: Any) -> tuple[str, ...]:
    text = html.unescape(str(value or "").strip())
    if not text or text.startswith("javascript:"):
        return ()
    parts = [part.strip() for chunk in text.split("|") for part in chunk.splitlines()]
    urls = []
    seen = set()
    for part in parts:
        if not part.startswith(("http://", "https://")):
            continue
        canonical = canonicalize_url(part)
        if canonical and canonical not in seen:
            seen.add(canonical)
            urls.append(part)
    return tuple(urls)


def _parse_datetime(value: Any, timezone: str) -> datetime | None:
    if value is None or value == "":
        return None
    tz = ZoneInfo(timezone)
    if isinstance(value, datetime):
        return value.replace(tzinfo=tz) if value.tzinfo is None else value
    text = str(value).strip()
    if not text:
        return None
    parsed = parser.parse(text, dayfirst=False)
    if parsed.tzinfo is None:
        if len(text) <= 10:
            return datetime.combine(parsed.date(), time.min, tzinfo=tz)
        return parsed.replace(tzinfo=tz)
    return parsed


def _datetime_to_text(value: datetime | None) -> str:
    return value.isoformat() if value else ""


def _file_mtime_utc(path: Path) -> str:
    return datetime.fromtimestamp(path.stat().st_mtime, tz=UTC).isoformat()


if __name__ == "__main__":
    raise SystemExit(main())
