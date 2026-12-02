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


def _flaky_client(outcomes):
    import httpx

    calls = []

    def handler(request):
        outcome = outcomes[len(calls)]
        calls.append(request.url)
        if isinstance(outcome, Exception):
            raise outcome
        return httpx.Response(outcome, request=request, json={"ok": outcome})

    return httpx.Client(transport=httpx.MockTransport(handler)), calls


def test_get_with_retry_recovers_from_transient_failures(monkeypatch):
    import httpx

    from edesk import collect

    sleeps = []
    monkeypatch.setattr(collect.time, "sleep", sleeps.append)
    client, calls = _flaky_client([httpx.RemoteProtocolError("Server disconnected"), 503, 200])

    response = collect.get_with_retry(client, "https://example.com/opendata")

    assert response.json() == {"ok": 200}
    assert len(calls) == 3
    assert sleeps == [2, 5]


def test_get_with_retry_gives_up_after_last_attempt(monkeypatch):
    import httpx
    import pytest

    from edesk import collect

    monkeypatch.setattr(collect.time, "sleep", lambda _: None)
    client, calls = _flaky_client([httpx.ReadTimeout("timed out")] * 3)

    with pytest.raises(httpx.ReadTimeout):
        collect.get_with_retry(client, "https://example.com/opendata")
    assert len(calls) == 3


def test_get_with_retry_does_not_retry_not_found(monkeypatch):
    import httpx
    import pytest

    from edesk import collect

    monkeypatch.setattr(collect.time, "sleep", lambda _: pytest.fail("must not sleep"))
    client, calls = _flaky_client([404])

    with pytest.raises(httpx.HTTPStatusError):
        collect.get_with_retry(client, "https://example.com/opendata")
    assert len(calls) == 1
