import json
from datetime import UTC, datetime

from edesk.public_site import build_public_site, main


CONFIG = """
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
    landing_url: https://example.com/p4
    data_url: https://example.com/p4/opendata
  - source_id: p2
    name: Praha 2
    enabled: true
    config_status: active
    adapter: ofn_jsonld
    landing_url: https://example.com/p2
    data_url: https://example.com/p2/opendata
  - source_id: p6
    name: Praha 6
    enabled: true
    config_status: active
    adapter: html
    landing_url: https://example.com/p6
"""


def _write_inputs(tmp_path, records):
    config = tmp_path / "sources.yaml"
    config.write_text(CONFIG, encoding="utf-8")
    jsonl = tmp_path / "run.jsonl"
    jsonl.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records), encoding="utf-8")
    run_log = tmp_path / "run.json"
    run_log.write_text(
        json.dumps(
            {
                "generated_at": "2026-12-02T08:00:00+00:00",
                "source_results": [
                    {"source_id": "p4", "runtime_state": "success", "notice_count": len(records)},
                    {"source_id": "p2", "runtime_state": "failed", "notice_count": 0, "error": "404"},
                    {"source_id": "p6", "runtime_state": "skipped", "notice_count": 0},
                ],
            }
        ),
        encoding="utf-8",
    )
    return config, jsonl, run_log


def test_build_public_site_writes_page_and_data(tmp_path):
    records = [
        {
            "source_id": "p4",
            "source_name": "Praha 4",
            "title": "Záměr prodeje pozemku parc. č. 123, k. ú. Michle",
            "notice_url": "https://example.com/p4/1",
            "published_at": "2026-11-30T23:30:00+00:00",
            "valid_until": "2026-12-16T00:00:00+01:00",
            "agenda": "Majetek",
            "document_urls": ["https://example.com/p4/1/zamer.pdf"],
        },
        {
            "source_id": "p4",
            "source_name": "Praha 4",
            "title": "Oznámení o přerušení dodávky elektřiny",
            "notice_url": "https://example.com/p4/2",
            "published_at": "2026-11-20T00:00:00+01:00",
            "valid_until": None,
            "agenda": None,
            "document_urls": [],
        },
    ]
    config, jsonl, run_log = _write_inputs(tmp_path, records)
    out = tmp_path / "public"

    summary = build_public_site(config, jsonl, run_log, out)

    assert summary["notices"] == 2
    assert summary["property_notices"] == 1
    assert summary["sources_ok"] == 1
    assert (out / "index.html").read_text(encoding="utf-8").startswith("<!doctype html>")
    assert (out / ".nojekyll").exists()

    payload = json.loads((out / "notices.json").read_text(encoding="utf-8"))
    assert payload["generated_at"] == "2026-12-02T09:00:00+01:00"
    assert {s["id"]: s["status"] for s in payload["sources"]} == {"p4": "ok", "p2": "failed", "p6": "skipped"}

    newest, older = payload["notices"]
    # Datum vyvěšení je převedené do pražského času (23:30 UTC = 0:30 následujícího dne).
    assert newest["p"] == "2026-12-01"
    assert newest["v"] == "2026-12-16"
    assert newest["k"] == 2
    assert "sale" in newest["x"] and "land" in newest["x"]
    assert newest["d"] == ["https://example.com/p4/1/zamer.pdf"]
    assert older["k"] == 0
    assert older["x"] == []
    assert older["v"] is None

    csv_text = (out / "notices.csv").read_text(encoding="utf-8-sig")
    assert csv_text.splitlines()[0].startswith("Úřad,Název,Vyvěšeno")
    assert 'Praha 4,"Záměr prodeje pozemku parc. č. 123, k. ú. Michle"' in csv_text


def test_main_fails_without_notices_so_previous_site_stays(tmp_path):
    config, jsonl, run_log = _write_inputs(tmp_path, [])

    code = main(
        [
            "--config",
            str(config),
            "--input",
            str(jsonl),
            "--run-log",
            str(run_log),
            "--output-dir",
            str(tmp_path / "public"),
        ]
    )

    assert code == 1


def test_build_public_site_without_run_log(tmp_path):
    records = [
        {
            "source_id": "p4",
            "title": "Vyhláška",
            "notice_url": "https://example.com/p4/3",
            "published_at": "2026-12-01",
        }
    ]
    config, jsonl, _ = _write_inputs(tmp_path, records)

    summary = build_public_site(config, jsonl, None, tmp_path / "public", generated_at=datetime(2026, 12, 2, tzinfo=UTC))

    payload = json.loads((tmp_path / "public" / "notices.json").read_text(encoding="utf-8"))
    assert summary["notices"] == 1
    assert {s["id"]: s["status"] for s in payload["sources"]}["p4"] == "ok"
    assert {s["id"]: s["status"] for s in payload["sources"]}["p2"] == "skipped"
