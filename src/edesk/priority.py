from __future__ import annotations

import argparse
import csv
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable


TRANSACTION_PATTERNS = {
    "sale": re.compile(r"\bprodej\w*", re.IGNORECASE),
    "exchange": re.compile(r"\bsm[eě]n\w*", re.IGNORECASE),
    "temporary_use": re.compile(
        r"\bz[aá]bor\w*|zvl[aá][šs]tn[ií]\s+u[zž][ií]v[aá]n[ií]|"
        r"filmov[aá]n[ií]|parkov[aá]n[ií]\s+technik\w*|"
        r"\bpron[aá]j\w*\s+č[aá]st\w*\s+(?:komunikac\w*|pozemk\w*)|"
        r"\bpronaj\w*\s+č[aá]st\w*\s+(?:komunikac\w*|pozemk\w*)",
        re.IGNORECASE,
    ),
    "lease": re.compile(r"\bpron[aá]j\w*|\bpronaj\w*|\bn[aá]jm\w*", re.IGNORECASE),
    "intent": re.compile(r"\bz[aá]m[eě]r\w*", re.IGNORECASE),
    "transfer": re.compile(r"\bp[řr]evod\w*", re.IGNORECASE),
    "easement": re.compile(r"\bv[eě]cn[eé]\s+b[řr]emen\w*", re.IGNORECASE),
}

REAL_ESTATE_PATTERNS = {
    "land": re.compile(r"pozem\w*|parc\.?", re.IGNORECASE),
    "cadastral_area": re.compile(r"k\.\s*[uú]\.?", re.IGNORECASE),
    "property": re.compile(r"nemovit\w*|majetk\w*", re.IGNORECASE),
    "unit": re.compile(r"byt\w*|nebyt\w*|jednotk\w*", re.IGNORECASE),
    "building": re.compile(r"budov\w*|stavb\w*|objekt\w*|gar[aá][zž]\w*", re.IGNORECASE),
}

URGENT_TRANSACTION_KEYS = {"sale", "exchange"}
TEMPORARY_USE_PRIORITY_EXCLUDED_KEYS = {"temporary_use", "intent"}

INFO_106_PATTERNS = (
    re.compile(r"\b106\s*/\s*1999\b", re.IGNORECASE),
    re.compile(r"\bz[aá]kon(?:a)?\s*(?:č\.?\s*)?106\b", re.IGNORECASE),
    re.compile(r"§\s*106\b", re.IGNORECASE),
    re.compile(r"\bz106\b", re.IGNORECASE),
    re.compile(r"svobodn[eé]m\s+p[řr][ií]stupu\s+k\s+informac", re.IGNORECASE),
    re.compile(r"odpov[eě][ďd]\s+na\s+ž[aá]dost\s+o\s+informac", re.IGNORECASE),
    re.compile(r"poskytnut[ií]\s+informac", re.IGNORECASE),
)


@dataclass(frozen=True)
class PriorityDecision:
    is_priority: bool
    is_urgent: bool
    transaction_hits: tuple[str, ...]
    real_estate_hits: tuple[str, ...]

    @property
    def priority_level(self) -> str:
        if self.is_urgent:
            return "urgent"
        if self.is_priority:
            return "priority"
        return "none"


def classify_record(record: dict) -> PriorityDecision:
    text = " ".join(
        str(record.get(key) or "") for key in ("title", "agenda", "notice_url", "document_urls")
    )
    transaction_hits = _normalize_transaction_hits(
        key for key, pattern in TRANSACTION_PATTERNS.items() if pattern.search(text)
    )
    real_estate_hits = tuple(key for key, pattern in REAL_ESTATE_PATTERNS.items() if pattern.search(text))
    priority_transaction_hits = _priority_transaction_hits(transaction_hits)
    is_priority = bool(priority_transaction_hits and real_estate_hits)
    title = str(record.get("title") or "")
    title_real_estate_hits = tuple(key for key, pattern in REAL_ESTATE_PATTERNS.items() if pattern.search(title))
    is_urgent = bool(
        is_priority and (set(priority_transaction_hits) & URGENT_TRANSACTION_KEYS) and title_real_estate_hits
    )
    return PriorityDecision(is_priority, is_urgent, transaction_hits, real_estate_hits)


def is_info_106_record(record: dict) -> bool:
    text = " ".join(
        str(record.get(key) or "") for key in ("title", "agenda", "notice_url", "document_urls")
    )
    return any(pattern.search(text) for pattern in INFO_106_PATTERNS)


def is_temporary_use_record(record: dict) -> bool:
    text = " ".join(
        str(record.get(key) or "") for key in ("title", "agenda", "notice_url", "document_urls")
    )
    return bool(TRANSACTION_PATTERNS["temporary_use"].search(text))


def _normalize_transaction_hits(keys: Iterable[str]) -> tuple[str, ...]:
    unique = []
    for key in keys:
        if key not in unique:
            unique.append(key)
    if "temporary_use" in unique and "lease" in unique:
        unique.remove("lease")
    return tuple(unique)


def _priority_transaction_hits(keys: Iterable[str]) -> tuple[str, ...]:
    unique = tuple(keys)
    if "temporary_use" not in unique:
        return unique
    return tuple(key for key in unique if key not in TEMPORARY_USE_PRIORITY_EXCLUDED_KEYS)


def load_jsonl(path: str | Path) -> list[dict]:
    return [json.loads(line) for line in Path(path).read_text(encoding="utf-8").splitlines() if line.strip()]


def priority_records(records: Iterable[dict]) -> list[dict]:
    selected = []
    for record in records:
        decision = classify_record(record)
        if not decision.is_priority:
            continue
        enriched = dict(record)
        enriched["priority_level"] = decision.priority_level
        enriched["transaction_hits"] = "|".join(decision.transaction_hits)
        enriched["real_estate_hits"] = "|".join(decision.real_estate_hits)
        selected.append(enriched)
    return selected


def write_priority_csv(path: str | Path, records: list[dict]) -> None:
    output = Path(path)
    output.parent.mkdir(parents=True, exist_ok=True)
    fields = [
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
    ]
    with output.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(records)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Identifikace prioritních záznamů")
    parser.add_argument("--input", required=True, help="JSONL výstup z edesk.collect")
    parser.add_argument("--output", required=True, help="CSV výstup prioritních záznamů")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    records = load_jsonl(args.input)
    selected = priority_records(records)
    write_priority_csv(args.output, selected)
    summary = {
        "records_total": len(records),
        "priority_records": len(selected),
        "urgent_records": sum(1 for record in selected if record["priority_level"] == "urgent"),
        "output": args.output,
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
