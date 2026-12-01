from __future__ import annotations

from pathlib import Path

import yaml

from edesk.models import AlertDecision, Notice
from edesk.normalize import normalize_title


def load_priority_rules(path: str | Path) -> dict:
    return yaml.safe_load(Path(path).read_text(encoding="utf-8"))


def evaluate_notice(notice: Notice, rules: dict) -> AlertDecision:
    text = normalize_title(" ".join([notice.title, notice.agenda or "", " ".join(notice.document_urls)]))
    alert_rules = rules.get("alert_rules", {})
    transaction_terms = tuple(_matched_terms(text, alert_rules.get("transaction_terms", [])))
    real_estate_terms = tuple(_matched_terms(text, alert_rules.get("real_estate_terms", [])))
    urgent_terms = tuple(_matched_terms(text, alert_rules.get("urgent_transaction_terms", [])))

    is_alert = bool(transaction_terms and real_estate_terms)
    is_urgent = bool(is_alert and urgent_terms and _title_has_real_estate(notice.title, alert_rules))
    return AlertDecision(
        is_alert=is_alert,
        is_urgent=is_urgent,
        matched_transaction_terms=transaction_terms,
        matched_real_estate_terms=real_estate_terms,
    )


def _matched_terms(text: str, terms: list[str]) -> list[str]:
    return [term for term in terms if normalize_title(term) in text]


def _title_has_real_estate(title: str, alert_rules: dict) -> bool:
    normalized = normalize_title(title)
    return any(normalize_title(term) in normalized for term in alert_rules.get("real_estate_terms", []))

