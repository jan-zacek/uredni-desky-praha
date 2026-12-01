import csv
import json
import sqlite3

from edesk.sync_local import rebuild_local_store


def test_rebuild_local_store_imports_data_and_writes_report(tmp_path):
    config = tmp_path / "sources.yaml"
    data_dir = tmp_path / "data"
    runs_dir = data_dir / "runs"
    state_dir = data_dir / "state"
    deltas_dir = data_dir / "deltas"
    legacy_dir = data_dir / "legacy"
    runs_dir.mkdir(parents=True)
    state_dir.mkdir(parents=True)
    deltas_dir.mkdir(parents=True)
    legacy_dir.mkdir(parents=True)

    config.write_text(
        """
defaults:
  encoding: utf-8
  timezone: Europe/Prague
  timeout_seconds: 30
  ssl_verify: true
  min_expected_notices: 1
sources:
  - source_id: p4
    name: Praha 4
    enabled: true
    config_status: active
    adapter: ofn_jsonld
    landing_url: https://example.com
    data_url: https://example.com/opendata
""",
        encoding="utf-8",
    )

    run_id = "20260605T120000Z"
    (runs_dir / f"{run_id}.json").write_text(
        json.dumps(
            {
                "generated_at": "2026-06-05T12:00:00+00:00",
                "run_id": run_id,
                "dry_run": False,
                "sources_total": 1,
                "sources_enabled": 1,
                "sources_disabled": 0,
                "notices_collected": 2,
                "changes_detected": 2,
                "source_results": [
                    {"source_id": "p4", "runtime_state": "success", "notice_count": 2, "error": None}
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    records = [
        {
            "notice_id": "n1",
            "source_id": "p4",
            "source_name": "Praha 4",
            "title": "Záměr prodeje pozemku",
            "notice_url": "https://example.com/n1",
            "published_at": "2026-06-05T10:00:00+02:00",
            "valid_until": "2026-06-20T23:59:59+02:00",
            "agenda": "Majetek",
            "document_urls": ["https://example.com/a.pdf"],
            "raw_hash": "hash1",
        },
        {
            "notice_id": "n2",
            "source_id": "p4",
            "source_name": "Praha 4",
            "title": "Pronájem části pozemku parc. č. 456 pro filmování",
            "notice_url": "https://example.com/n2",
            "published_at": "2026-06-04T10:00:00+02:00",
            "valid_until": "2026-06-04T23:59:59+02:00",
            "document_urls": [],
            "raw_hash": "hash2",
        },
    ]
    (runs_dir / f"{run_id}.jsonl").write_text(
        "\n".join(json.dumps(record, ensure_ascii=False) for record in records) + "\n",
        encoding="utf-8",
    )
    with (runs_dir / f"{run_id}-priority.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=[
                "priority_level",
                "source_id",
                "title",
                "notice_url",
                "published_at",
                "valid_until",
                "transaction_hits",
                "real_estate_hits",
                "notice_id",
                "document_urls",
            ],
        )
        writer.writeheader()
        writer.writerow(
            {
                "priority_level": "urgent",
                "source_id": "p4",
                "title": "Odpověď na žádost o informace dle zákona č. 106/1999 Sb. - záměr prodeje pozemku",
                "notice_url": "https://example.com/n1",
                "published_at": "2026-06-05T10:00:00+02:00",
                "valid_until": "2026-06-20T23:59:59+02:00",
                "transaction_hits": "sale",
                "real_estate_hits": "land",
                "notice_id": "n1",
                "document_urls": "https://example.com/a.pdf",
            }
        )
        writer.writerow(
            {
                "priority_level": "priority",
                "source_id": "p4",
                "title": "Pronájem části pozemku parc. č. 456 pro filmování",
                "notice_url": "https://example.com/n2",
                "published_at": "2026-06-04T10:00:00+02:00",
                "valid_until": "2026-06-04T23:59:59+02:00",
                "transaction_hits": "lease",
                "real_estate_hits": "land",
                "notice_id": "n2",
                "document_urls": "",
            }
        )
    legacy_record = {
        "notice_id": "legacy-1",
        "source_id": "p4",
        "source_name": "Praha 4",
        "title": "Legacy záznam z Power Automate",
        "notice_url": "https://example.com/legacy",
        "published_at": "2025-01-01T00:00:00+01:00",
        "valid_until": "2025-02-01T00:00:00+01:00",
        "agenda": "Legacy agenda",
        "document_urls": ["https://example.com/legacy.pdf"],
        "raw_hash": "legacy-hash",
        "legacy_source": "powerautomate_excel_2026-0614_edesk_archiv",
        "legacy_imported_at": "2026-06-14T20:00:00+00:00",
    }
    (legacy_dir / "powerautomate-baseline.jsonl").write_text(
        json.dumps(legacy_record, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    with (state_dir / "sent_alerts.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=["alert_id", "notice_id", "priority_level", "sent_at", "title", "notice_url"],
        )
        writer.writeheader()
        writer.writerow(
            {
                "alert_id": "urgent:n1",
                "notice_id": "n1",
                "priority_level": "urgent",
                "sent_at": "2026-06-05T12:01:00+00:00",
                "title": "Odpověď na žádost o informace dle zákona č. 106/1999 Sb. - záměr prodeje pozemku",
                "notice_url": "https://example.com/n1",
            }
        )

    database = tmp_path / "edesk.sqlite"
    report = tmp_path / "site" / "index.html"
    summary = rebuild_local_store(config, data_dir, database, report)

    assert summary["runs"] == 1
    assert summary["notices"] == 3
    assert summary["legacy_notices"] == 1
    assert summary["alerts"] == 2
    assert summary["sent_alerts"] == 1
    assert report.exists()
    report_text = report.read_text(encoding="utf-8")
    assert "záměr prodeje pozemku" in report_text
    assert "Praha 4 - aktuální deska" in report_text
    assert "Problémové zdroje a výjimky" in report_text
    assert "report-search" in report_text
    assert "5. 6. 2026 14:00" in report_text
    assert "data-published-date=\"2026-06-05\"" in report_text
    assert "data-sort=\"publishedTs\"" in report_text
    assert "data-filter=\"active\"" in report_text
    assert "data-filter=\"archive\"" in report_text
    assert "data-expired=\"1\"" in report_text
    assert "Archivní priority" in report_text
    assert "Legacy PA reference" in report_text
    assert "Nejzajímavější dnes a včera" in report_text
    assert "Poskytnutí informace" in report_text
    assert "Zábor / dočasné užití" in report_text
    assert "Prodej" in report_text
    assert "Pozemek" in report_text
    assert "data-hit-filter=\"transaction\"" in report_text

    with sqlite3.connect(database) as connection:
        assert connection.execute("select count(*) from source_health").fetchone()[0] == 1
        assert connection.execute("select count(*) from legacy_notices").fetchone()[0] == 1
        assert connection.execute("select title from notices where notice_id = 'legacy-1'").fetchone()[0] == "Legacy záznam z Power Automate"
        assert connection.execute("select count(*) from alerts where priority_level = 'urgent'").fetchone()[0] == 1
        assert connection.execute("select attachment_mode from sources where source_id = 'p4'").fetchone()[0] == "priority"
