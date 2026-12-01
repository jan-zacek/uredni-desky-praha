from __future__ import annotations

import argparse
import csv
import json
import sqlite3
from pathlib import Path
from typing import Any, Iterable

from edesk.config import load_sources
from edesk.report import write_html_report


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Lokální import dat úředních desek do SQLite a HTML reportu")
    parser.add_argument("--config", default="config/sources.yaml", help="Cesta ke konfiguraci zdrojů")
    parser.add_argument("--data-dir", default="data", help="Adresář s runtime daty z VPS nebo lokálu")
    parser.add_argument("--database", default="edesk.sqlite", help="Cílová SQLite databáze")
    parser.add_argument("--report", default="site/index.html", help="Cílový lokální HTML report")
    parser.add_argument("--no-report", action="store_true", help="Nevytvářet HTML report")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    summary = rebuild_local_store(args.config, args.data_dir, args.database, None if args.no_report else args.report)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


def rebuild_local_store(
    config_path: str | Path,
    data_dir: str | Path,
    database_path: str | Path,
    report_path: str | Path | None = "site/index.html",
) -> dict[str, Any]:
    db_path = Path(database_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)

    with sqlite3.connect(db_path) as connection:
        connection.row_factory = sqlite3.Row
        initialize_schema(connection)
        clear_data(connection)
        import_sources(connection, config_path)
        import_run_files(connection, data_dir)
        import_legacy_files(connection, data_dir)
        import_deltas(connection, data_dir)
        import_seen_state(connection, data_dir)
        import_sent_alerts(connection, data_dir)
        connection.commit()

    if report_path:
        write_html_report(db_path, report_path, timezone=_report_timezone(config_path))

    with sqlite3.connect(db_path) as connection:
        return {
            "database": str(db_path),
            "report": str(report_path) if report_path else None,
            "runs": _scalar(connection, "select count(*) from runs"),
            "notices": _scalar(connection, "select count(*) from notices"),
            "legacy_notices": _scalar(connection, "select count(*) from legacy_notices"),
            "alerts": _scalar(connection, "select count(*) from alerts"),
            "sent_alerts": _scalar(connection, "select count(*) from sent_alerts"),
        }


def initialize_schema(connection: sqlite3.Connection) -> None:
    connection.executescript(
        """
        drop table if exists sent_alerts;
        drop table if exists alerts;
        drop table if exists legacy_notices;
        drop table if exists deltas;
        drop table if exists notice_runs;
        drop table if exists notices;
        drop table if exists source_health;
        drop table if exists runs;
        drop table if exists sources;

        create table if not exists sources (
            source_id text primary key,
            name text not null,
            enabled integer not null,
            config_status text not null,
            adapter text not null,
            attachment_mode text not null,
            landing_url text not null,
            data_url text,
            min_expected_notices integer not null,
            disabled_reason text,
            notes text
        );

        create table if not exists runs (
            run_id text primary key,
            generated_at text,
            dry_run integer not null,
            sources_total integer not null,
            sources_enabled integer not null,
            sources_disabled integer not null,
            notices_collected integer not null,
            changes_detected integer not null
        );

        create table if not exists source_health (
            run_id text not null,
            source_id text not null,
            runtime_state text not null,
            notice_count integer not null,
            error text,
            primary key (run_id, source_id)
        );

        create table if not exists notices (
            notice_id text primary key,
            source_id text not null,
            source_name text,
            title text not null,
            notice_url text not null,
            published_at text,
            valid_until text,
            agenda text,
            document_urls_json text not null,
            raw_hash text,
            first_seen_at text,
            last_seen_at text,
            last_run_id text
        );

        create table if not exists notice_runs (
            run_id text not null,
            notice_id text not null,
            primary key (run_id, notice_id)
        );

        create table if not exists legacy_notices (
            notice_id text primary key,
            source_id text not null,
            source_name text,
            title text not null,
            notice_url text not null,
            published_at text,
            valid_until text,
            agenda text,
            document_urls_json text not null,
            raw_hash text,
            legacy_source text not null,
            legacy_imported_at text
        );

        create table if not exists deltas (
            run_id text not null,
            notice_id text not null,
            change_type text not null,
            source_id text not null,
            title text not null,
            notice_url text not null,
            published_at text,
            valid_until text,
            first_seen_at text,
            last_seen_at text,
            document_urls text,
            primary key (run_id, notice_id, change_type)
        );

        create table if not exists alerts (
            run_id text not null,
            alert_id text not null,
            notice_id text not null,
            priority_level text not null,
            source_id text not null,
            title text not null,
            notice_url text not null,
            published_at text,
            valid_until text,
            transaction_hits text,
            real_estate_hits text,
            document_urls text,
            primary key (run_id, alert_id)
        );

        create table if not exists sent_alerts (
            alert_id text primary key,
            notice_id text,
            priority_level text,
            sent_at text,
            title text,
            notice_url text
        );

        create index if not exists idx_notices_source on notices(source_id);
        create index if not exists idx_legacy_notices_source on legacy_notices(source_id);
        create index if not exists idx_alerts_run on alerts(run_id, priority_level);
        create index if not exists idx_source_health_run on source_health(run_id, runtime_state);
        """
    )


def clear_data(connection: sqlite3.Connection) -> None:
    for table in (
        "sources",
        "runs",
        "source_health",
        "notices",
        "notice_runs",
        "legacy_notices",
        "deltas",
        "alerts",
        "sent_alerts",
    ):
        connection.execute(f"delete from {table}")


def import_sources(connection: sqlite3.Connection, config_path: str | Path) -> None:
    rows = [
        (
            source.source_id,
            source.name,
            int(source.enabled),
            source.config_status.value,
            source.adapter.value,
            source.attachment_mode.value,
            source.landing_url,
            source.data_url,
            source.min_expected_notices,
            source.disabled_reason,
            source.notes,
        )
        for source in load_sources(config_path)
    ]
    connection.executemany(
        """
        insert into sources (
            source_id, name, enabled, config_status, adapter, attachment_mode,
            landing_url, data_url, min_expected_notices, disabled_reason, notes
        )
        values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        rows,
    )


def _report_timezone(config_path: str | Path) -> str:
    sources = load_sources(config_path)
    if not sources:
        return "Europe/Prague"
    return sources[0].timezone


def import_run_files(connection: sqlite3.Connection, data_dir: str | Path) -> None:
    runs_dir = Path(data_dir) / "runs"
    for run_log_path in sorted(runs_dir.glob("*.json")):
        run = json.loads(run_log_path.read_text(encoding="utf-8"))
        run_id = str(run.get("run_id") or run_log_path.stem)
        connection.execute(
            """
            insert into runs (
                run_id, generated_at, dry_run, sources_total, sources_enabled,
                sources_disabled, notices_collected, changes_detected
            )
            values (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                run_id,
                run.get("generated_at"),
                int(bool(run.get("dry_run"))),
                int(run.get("sources_total") or 0),
                int(run.get("sources_enabled") or 0),
                int(run.get("sources_disabled") or 0),
                int(run.get("notices_collected") or 0),
                int(run.get("changes_detected") or 0),
            ),
        )
        import_source_health(connection, run_id, run.get("source_results") or [])
        import_run_notices(connection, run_id, run_log_path.with_suffix(".jsonl"))
        import_priority_csv(connection, run_id, runs_dir / f"{run_id}-priority.csv")


def import_source_health(connection: sqlite3.Connection, run_id: str, source_results: Iterable[dict]) -> None:
    rows = [
        (
            run_id,
            str(result.get("source_id") or ""),
            str(result.get("runtime_state") or ""),
            int(result.get("notice_count") or 0),
            result.get("error"),
        )
        for result in source_results
    ]
    connection.executemany(
        """
        insert into source_health (run_id, source_id, runtime_state, notice_count, error)
        values (?, ?, ?, ?, ?)
        """,
        rows,
    )


def import_run_notices(connection: sqlite3.Connection, run_id: str, jsonl_path: Path) -> None:
    if not jsonl_path.exists():
        return
    for record in _read_jsonl(jsonl_path):
        notice_id = str(record.get("notice_id") or "")
        if not notice_id:
            continue
        document_urls = _document_urls_json(record.get("document_urls"))
        connection.execute(
            """
            insert into notices (
                notice_id, source_id, source_name, title, notice_url, published_at, valid_until,
                agenda, document_urls_json, raw_hash, last_run_id
            )
            values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            on conflict(notice_id) do update set
                source_id = excluded.source_id,
                source_name = excluded.source_name,
                title = excluded.title,
                notice_url = excluded.notice_url,
                published_at = excluded.published_at,
                valid_until = excluded.valid_until,
                agenda = excluded.agenda,
                document_urls_json = excluded.document_urls_json,
                raw_hash = excluded.raw_hash,
                last_run_id = excluded.last_run_id
            """,
            (
                notice_id,
                record.get("source_id") or "",
                record.get("source_name") or "",
                record.get("title") or "",
                record.get("notice_url") or "",
                record.get("published_at"),
                record.get("valid_until"),
                record.get("agenda"),
                document_urls,
                record.get("raw_hash"),
                run_id,
            ),
        )
        connection.execute(
            "insert or ignore into notice_runs (run_id, notice_id) values (?, ?)",
            (run_id, notice_id),
        )


def import_priority_csv(connection: sqlite3.Connection, run_id: str, path: Path) -> None:
    if not path.exists():
        return
    with path.open("r", encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            alert_id = _alert_id(row)
            connection.execute(
                """
                insert or replace into alerts (
                    run_id, alert_id, notice_id, priority_level, source_id, title, notice_url,
                    published_at, valid_until, transaction_hits, real_estate_hits, document_urls
                )
                values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    run_id,
                    alert_id,
                    row.get("notice_id") or "",
                    row.get("priority_level") or "",
                    row.get("source_id") or "",
                    row.get("title") or "",
                    row.get("notice_url") or "",
                    row.get("published_at"),
                    row.get("valid_until"),
                    row.get("transaction_hits"),
                    row.get("real_estate_hits"),
                    row.get("document_urls"),
                ),
            )


def import_legacy_files(connection: sqlite3.Connection, data_dir: str | Path) -> None:
    legacy_dir = Path(data_dir) / "legacy"
    for path in sorted(legacy_dir.glob("*.jsonl")):
        for record in _read_jsonl(path):
            notice_id = str(record.get("notice_id") or "")
            if not notice_id:
                continue
            document_urls = _document_urls_json(record.get("document_urls"))
            legacy_row = (
                notice_id,
                record.get("source_id") or "",
                record.get("source_name") or "",
                record.get("title") or "",
                record.get("notice_url") or "",
                record.get("published_at"),
                record.get("valid_until"),
                record.get("agenda"),
                document_urls,
                record.get("raw_hash"),
                record.get("legacy_source") or path.name,
                record.get("legacy_imported_at"),
            )
            connection.execute(
                """
                insert or replace into legacy_notices (
                    notice_id, source_id, source_name, title, notice_url, published_at, valid_until,
                    agenda, document_urls_json, raw_hash, legacy_source, legacy_imported_at
                )
                values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                legacy_row,
            )
            connection.execute(
                """
                insert or ignore into notices (
                    notice_id, source_id, source_name, title, notice_url, published_at, valid_until,
                    agenda, document_urls_json, raw_hash, first_seen_at, last_seen_at, last_run_id
                )
                values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    legacy_row[0],
                    legacy_row[1],
                    legacy_row[2],
                    legacy_row[3],
                    legacy_row[4],
                    legacy_row[5],
                    legacy_row[6],
                    legacy_row[7],
                    legacy_row[8],
                    legacy_row[9],
                    record.get("legacy_imported_at"),
                    record.get("legacy_imported_at"),
                    None,
                ),
            )


def import_deltas(connection: sqlite3.Connection, data_dir: str | Path) -> None:
    for path in sorted((Path(data_dir) / "deltas").glob("*.csv")):
        run_id = path.stem
        with path.open("r", encoding="utf-8", newline="") as handle:
            for row in csv.DictReader(handle):
                notice_id = row.get("notice_id") or ""
                if not notice_id:
                    continue
                connection.execute(
                    """
                    insert or replace into deltas (
                        run_id, notice_id, change_type, source_id, title, notice_url,
                        published_at, valid_until, first_seen_at, last_seen_at, document_urls
                    )
                    values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        run_id,
                        notice_id,
                        row.get("change_type") or "",
                        row.get("source_id") or "",
                        row.get("title") or "",
                        row.get("notice_url") or "",
                        row.get("published_at"),
                        row.get("valid_until"),
                        row.get("first_seen_at"),
                        row.get("last_seen_at"),
                        row.get("document_urls"),
                    ),
                )


def import_seen_state(connection: sqlite3.Connection, data_dir: str | Path) -> None:
    path = Path(data_dir) / "state" / "seen_notices.csv"
    if not path.exists():
        return
    with path.open("r", encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            notice_id = row.get("notice_id") or ""
            if not notice_id:
                continue
            connection.execute(
                """
                update notices
                set first_seen_at = ?, last_seen_at = ?
                where notice_id = ?
                """,
                (row.get("first_seen_at"), row.get("last_seen_at"), notice_id),
            )


def import_sent_alerts(connection: sqlite3.Connection, data_dir: str | Path) -> None:
    path = Path(data_dir) / "state" / "sent_alerts.csv"
    if not path.exists():
        return
    with path.open("r", encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            alert_id = row.get("alert_id") or ""
            if not alert_id:
                continue
            connection.execute(
                """
                insert or replace into sent_alerts (
                    alert_id, notice_id, priority_level, sent_at, title, notice_url
                )
                values (?, ?, ?, ?, ?, ?)
                """,
                (
                    alert_id,
                    row.get("notice_id"),
                    row.get("priority_level"),
                    row.get("sent_at"),
                    row.get("title"),
                    row.get("notice_url"),
                ),
            )


def _read_jsonl(path: Path) -> Iterable[dict]:
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if line:
                yield json.loads(line)


def _document_urls_json(value: Any) -> str:
    if isinstance(value, list):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, tuple):
        return json.dumps(list(value), ensure_ascii=False)
    if not value:
        return "[]"
    return json.dumps([str(value)], ensure_ascii=False)


def _alert_id(row: dict) -> str:
    notice_id = row.get("notice_id") or row.get("notice_url") or row.get("title") or ""
    return f"{row.get('priority_level', 'priority')}:{notice_id}"


def _scalar(connection: sqlite3.Connection, query: str) -> int:
    return int(connection.execute(query).fetchone()[0])


if __name__ == "__main__":
    raise SystemExit(main())
