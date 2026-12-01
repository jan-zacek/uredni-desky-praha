import csv
import json

from edesk.ingest import ingest_runs


def test_ingest_runs_updates_local_state_delta_and_priority(tmp_path):
    runs_dir = tmp_path / "data" / "runs"
    state_dir = tmp_path / "data" / "state"
    delta_dir = tmp_path / "data" / "deltas"
    runs_dir.mkdir(parents=True)
    state_dir.mkdir(parents=True)
    delta_dir.mkdir(parents=True)

    run_id = "20260627T052000Z"
    record = {
        "notice_id": "n1",
        "source_id": "p4",
        "source_name": "Praha 4",
        "title": "Záměr prodeje pozemku parc. č. 123",
        "notice_url": "https://example.com/n1",
        "published_at": "2026-06-27T05:00:00+02:00",
        "valid_until": "2026-07-12T23:59:59+02:00",
        "agenda": "Majetek",
        "document_urls": ["https://example.com/a.pdf"],
        "raw_hash": "hash1",
    }
    (runs_dir / f"{run_id}.jsonl").write_text(json.dumps(record, ensure_ascii=False) + "\n", encoding="utf-8")
    (runs_dir / f"{run_id}.json").write_text(
        json.dumps(
            {
                "run_id": run_id,
                "generated_at": "2026-06-27T05:20:00+00:00",
                "dry_run": False,
                "notices_collected": 1,
                "changes_detected": 0,
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    summary = ingest_runs(runs_dir, state_dir, delta_dir, write_state=True)

    assert summary["processed_runs"][0]["run_id"] == run_id
    assert summary["processed_runs"][0]["changes"] == 1
    assert summary["processed_runs"][0]["priority_records"] == 1
    assert (runs_dir / f"{run_id}-priority.csv").exists()
    assert (delta_dir / f"{run_id}.csv").exists()
    assert (state_dir / "seen_notices.csv").exists()

    with (runs_dir / f"{run_id}-priority.csv").open(encoding="utf-8", newline="") as handle:
        priority_rows = list(csv.DictReader(handle))
    assert priority_rows[0]["transaction_hits"] == "sale|intent"
    assert priority_rows[0]["real_estate_hits"] == "land"

    run_log = json.loads((runs_dir / f"{run_id}.json").read_text(encoding="utf-8"))
    assert run_log["changes_detected"] == 1
    assert "locally_ingested_at" in run_log

    second_summary = ingest_runs(runs_dir, state_dir, delta_dir, write_state=True)
    assert second_summary["processed_runs"] == []
    assert second_summary["skipped_runs"] == 1
