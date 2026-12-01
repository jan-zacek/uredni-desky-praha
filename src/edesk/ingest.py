from __future__ import annotations

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from dateutil import parser

from edesk.models import Notice
from edesk.priority import priority_records, write_priority_csv
from edesk.state import diff_notices, load_seen, merge_seen, write_delta, write_seen


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Lokální zařazení výstupů z VPS collectoru")
    parser.add_argument("--runs-dir", default="data/runs", help="Adresář s JSONL výstupy collectoru")
    parser.add_argument("--state-dir", default="data/state", help="Lokální state adresář")
    parser.add_argument("--delta-dir", default="data/deltas", help="Lokální adresář pro delta CSV")
    parser.add_argument("--write-state", action="store_true", help="Zapsat aktualizovaný lokální state")
    parser.add_argument("--force", action="store_true", help="Zpracovat i běhy, které už mají priority CSV")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    summary = ingest_runs(
        runs_dir=args.runs_dir,
        state_dir=args.state_dir,
        delta_dir=args.delta_dir,
        write_state=args.write_state,
        force=args.force,
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


def ingest_runs(
    runs_dir: str | Path = "data/runs",
    state_dir: str | Path = "data/state",
    delta_dir: str | Path = "data/deltas",
    write_state: bool = False,
    force: bool = False,
) -> dict[str, Any]:
    runs_path = Path(runs_dir)
    state_path = Path(state_dir)
    delta_path = Path(delta_dir)
    state_path.mkdir(parents=True, exist_ok=True)
    delta_path.mkdir(parents=True, exist_ok=True)

    seen_file = state_path / "seen_notices.csv"
    seen = load_seen(seen_file)
    processed = []
    skipped = []

    for jsonl_path in sorted(runs_path.glob("*.jsonl")):
        run_id = jsonl_path.stem
        priority_path = runs_path / f"{run_id}-priority.csv"
        if priority_path.exists() and not force:
            skipped.append(run_id)
            continue

        records = load_jsonl(jsonl_path)
        notices = [_notice_from_record(record) for record in records]
        changes = diff_notices(notices, seen)
        write_delta(delta_path / f"{run_id}.csv", changes, seen)
        seen = merge_seen(notices, seen)
        selected = priority_records(records)
        write_priority_csv(priority_path, selected)
        _update_run_log(runs_path / f"{run_id}.json", changes)
        processed.append(
            {
                "run_id": run_id,
                "records": len(records),
                "changes": len(changes),
                "priority_records": len(selected),
            }
        )

    if write_state:
        write_seen(seen_file, seen)

    return {
        "runs_dir": str(runs_path),
        "processed_runs": processed,
        "skipped_runs": len(skipped),
        "write_state": write_state,
        "seen_notices": len(seen),
    }


def load_jsonl(path: str | Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in Path(path).read_text(encoding="utf-8").splitlines() if line.strip()]


def _notice_from_record(record: dict[str, Any]) -> Notice:
    return Notice(
        source_id=str(record.get("source_id") or ""),
        source_name=str(record.get("source_name") or ""),
        title=str(record.get("title") or ""),
        notice_url=str(record.get("notice_url") or ""),
        published_at=_parse_datetime(record.get("published_at")),
        valid_until=_parse_datetime(record.get("valid_until")),
        agenda=record.get("agenda") or None,
        document_urls=tuple(_document_urls(record.get("document_urls"))),
        raw_hash=str(record.get("raw_hash") or ""),
    )


def _parse_datetime(value: Any) -> datetime | None:
    if value in (None, ""):
        return None
    parsed = parser.isoparse(str(value))
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=UTC)
    return parsed


def _document_urls(value: Any) -> list[str]:
    if value in (None, ""):
        return []
    if isinstance(value, list):
        return [str(item) for item in value if item]
    return [item for item in str(value).split("|") if item]


def _update_run_log(path: Path, changes: list[Any]) -> None:
    if not path.exists():
        return
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["changes_detected"] = len(changes)
    payload["locally_ingested_at"] = datetime.now(UTC).isoformat()
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    raise SystemExit(main())
