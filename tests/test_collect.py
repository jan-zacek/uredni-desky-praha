import json

from edesk.collect import main as collect_main


def test_collect_dry_run_accepts_explicit_run_id(tmp_path):
    config = tmp_path / "sources.yaml"
    run_log = tmp_path / "run.json"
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

    result = collect_main(
        [
            "--config",
            str(config),
            "--dry-run",
            "--run-id",
            "20260627T052000Z",
            "--run-log",
            str(run_log),
        ]
    )

    assert result == 0
    payload = json.loads(run_log.read_text(encoding="utf-8"))
    assert payload["run_id"] == "20260627T052000Z"
    assert payload["dry_run"] is True
