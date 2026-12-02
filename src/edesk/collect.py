from __future__ import annotations

import argparse
import json
import time
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import httpx

from edesk.adapters.html import extract_document_urls
from edesk.adapters.ofn_jsonld import parse_ofn_jsonld
from edesk.adapters.onnm import parse_onnm_html
from edesk.config import load_sources
from edesk.dedupe import notice_id, stable_hash
from edesk.models import AdapterKind, Notice, SourceConfig, RuntimeState
from edesk.state import diff_notices, load_seen, merge_seen, write_delta, write_seen


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Sběr úředních desek")
    parser.add_argument("--config", default="config/sources.yaml", help="Cesta ke konfiguraci zdrojů")
    parser.add_argument("--source-id", default=None, help="Volitelně načíst jen jeden source_id")
    parser.add_argument("--dry-run", action="store_true", help="Pouze validuje konfiguraci a vypíše souhrn")
    parser.add_argument("--output", default=None, help="Volitelný JSONL výstup normalizovaných záznamů")
    parser.add_argument("--limit", type=int, default=None, help="Volitelně omezit počet vypsaných záznamů")
    parser.add_argument("--run-log", default=None, help="Volitelná cesta k JSON run logu")
    parser.add_argument("--state-dir", default=None, help="Adresář se state CSV soubory")
    parser.add_argument("--delta-dir", default=None, help="Adresář pro delta CSV soubory")
    parser.add_argument("--write-state", action="store_true", help="Zapsat aktualizovaný deduplikační stav")
    parser.add_argument("--enrich-details", action="store_true", help="Dohledat přílohy z detailu záznamu")
    parser.add_argument("--run-id", default=None, help="Volitelný identifikátor běhu, např. 20260627T052000Z")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    sources = load_sources(args.config)
    if args.source_id:
        sources = [source for source in sources if source.source_id == args.source_id]
        if not sources:
            raise SystemExit(f"Unknown source_id: {args.source_id}")
    active = [source for source in sources if source.enabled]
    disabled = [source for source in sources if not source.enabled]
    notices: list[Notice] = []
    source_results = []
    changes = []
    run_id = args.run_id or datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    if not args.dry_run:
        for source in active:
            result = collect_source(source, enrich_details=args.enrich_details, limit=args.limit)
            source_results.append(result)
            notices.extend(result["notices"])
        if args.limit is not None:
            notices = notices[: args.limit]
        if args.output:
            write_jsonl(args.output, notices)
        if args.state_dir:
            state_path = Path(args.state_dir) / "seen_notices.csv"
            seen = load_seen(state_path)
            changes = diff_notices(notices, seen)
            if args.delta_dir:
                write_delta(Path(args.delta_dir) / f"{run_id}.csv", changes, seen)
            if args.write_state:
                write_seen(state_path, merge_seen(notices, seen))
    summary = {
        "generated_at": datetime.now(UTC).isoformat(),
        "run_id": run_id,
        "dry_run": args.dry_run,
        "sources_total": len(sources),
        "sources_enabled": len(active),
        "sources_disabled": len(disabled),
        "notices_collected": len(notices),
        "changes_detected": len(changes),
        "source_results": [
            {
                "source_id": result["source"].source_id,
                "runtime_state": result["runtime_state"].value,
                "notice_count": len(result["notices"]),
                "error": result["error"],
            }
            for result in source_results
        ],
        "disabled_sources": [
            {
                "source_id": source.source_id,
                "name": source.name,
                "config_status": source.config_status.value,
                "disabled_reason": source.disabled_reason,
            }
            for source in disabled
        ],
    }
    if args.run_log:
        path = Path(args.run_log)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


def collect_source(source: SourceConfig, enrich_details: bool = False, limit: int | None = None) -> dict:
    try:
        if source.adapter == AdapterKind.OFN_JSONLD:
            payload = fetch_json(source)
            notices = parse_ofn_jsonld(source, payload)
        elif source.adapter == AdapterKind.ONNM_HTML:
            payload = fetch_text(source)
            notices = parse_onnm_html(source, payload)
        else:
            return {
                "source": source,
                "runtime_state": RuntimeState.SKIPPED,
                "notices": [],
                "error": f"adapter {source.adapter.value} is not implemented yet",
            }
        if limit is not None:
            notices = notices[:limit]
        if enrich_details or source.adapter == AdapterKind.ONNM_HTML:
            notices = enrich_notice_details(source, notices)

        runtime_state = RuntimeState.SUCCESS
        if len(notices) < source.min_expected_notices:
            runtime_state = RuntimeState.SUSPECT
        return {"source": source, "runtime_state": runtime_state, "notices": notices, "error": None}
    except Exception as exc:  # noqa: BLE001 - failure is captured per source
        return {"source": source, "runtime_state": RuntimeState.FAILED, "notices": [], "error": str(exc)}


def enrich_notice_details(source: SourceConfig, notices: list[Notice]) -> list[Notice]:
    enriched: list[Notice] = []
    with httpx.Client(
        timeout=source.timeout_seconds,
        verify=source.ssl_verify,
        follow_redirects=True,
        headers={"User-Agent": "edesk-monitor/0.1 (+https://github.com/jan-zacek/uredni-desky-praha)"},
    ) as client:
        for notice in notices:
            if not notice.notice_url:
                enriched.append(notice)
                continue
            response = get_with_retry(client, notice.notice_url)
            document_urls = extract_document_urls(notice.notice_url, response.text)
            if document_urls:
                enriched.append(
                    replace(
                        notice,
                        document_urls=document_urls,
                        raw_hash=stable_hash(notice.raw_hash or "", *document_urls),
                    )
                )
            else:
                enriched.append(notice)
    return enriched


# Pauzy mezi pokusy v sekundách: 3 pokusy celkem.
RETRY_DELAYS_SECONDS = (2, 5)
RETRYABLE_STATUS_CODES = {429, 500, 502, 503, 504}


def get_with_retry(client: httpx.Client, url: str) -> httpx.Response:
    """GET s opakováním při výpadku sítě, timeoutu nebo dočasné chybě serveru (429/5xx).

    Chyby jako 404 se neopakují - další pokus by dopadl stejně.
    """
    for delay in (*RETRY_DELAYS_SECONDS, None):
        try:
            response = client.get(url)
        except httpx.TransportError:
            if delay is None:
                raise
        else:
            if response.status_code not in RETRYABLE_STATUS_CODES or delay is None:
                response.raise_for_status()
                return response
        time.sleep(delay)
    raise AssertionError("unreachable")


def fetch_json(source: SourceConfig) -> dict:
    url = source.data_url or source.landing_url
    with httpx.Client(
        timeout=source.timeout_seconds,
        verify=source.ssl_verify,
        follow_redirects=True,
        headers={"User-Agent": "edesk-monitor/0.1 (+https://github.com/jan-zacek/uredni-desky-praha)"},
    ) as client:
        response = get_with_retry(client, url)
        return response.json()


def fetch_text(source: SourceConfig) -> str:
    url = source.data_url or source.landing_url
    with httpx.Client(
        timeout=source.timeout_seconds,
        verify=source.ssl_verify,
        follow_redirects=True,
        headers={"User-Agent": "edesk-monitor/0.1 (+https://github.com/jan-zacek/uredni-desky-praha)"},
    ) as client:
        response = get_with_retry(client, url)
        if source.encoding:
            response.encoding = source.encoding
        return response.text


def write_jsonl(path: str | Path, notices: list[Notice]) -> None:
    output = Path(path)
    output.parent.mkdir(parents=True, exist_ok=True)
    lines = [json.dumps(notice_to_json(notice), ensure_ascii=False, sort_keys=True) for notice in notices]
    output.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")


def notice_to_json(notice: Notice) -> dict:
    payload = notice.to_dict()
    payload["notice_id"] = notice_id(notice)
    return payload


if __name__ == "__main__":
    raise SystemExit(main())
