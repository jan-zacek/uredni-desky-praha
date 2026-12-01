from datetime import UTC, datetime

import httpx

from edesk.notify import (
    _postmark_error_detail,
    alert_id,
    append_sent_ledger,
    build_digest,
    build_email_message,
    load_sent_ledger,
    notification_records,
    parse_recipients,
    split_messages,
    unsent_records,
)


def _record(priority_level: str = "priority") -> dict:
    return {
        "priority_level": priority_level,
        "notice_id": "abc",
        "title": "Záměr prodeje pozemku",
        "notice_url": "https://example.com/notice",
        "transaction_hits": "sale",
        "real_estate_hits": "land",
    }


def test_digest_contains_priority_record():
    message = build_digest([_record()])

    assert "1 prioritní" in message.subject
    assert "Záměr prodeje pozemku" in message.text_body
    assert "https://example.com/notice" in message.html_body


def test_urgent_record_gets_digest_and_solo_message():
    digest, urgent = split_messages([_record("urgent")])

    assert digest is not None
    assert len(urgent) == 1
    assert urgent[0].subject.startswith("URGENT")


def test_sent_ledger_filters_duplicate_alerts(tmp_path):
    ledger = tmp_path / "sent_alerts.csv"
    record = _record()

    append_sent_ledger(ledger, [record], sent_at=datetime(2026, 6, 5, tzinfo=UTC))
    sent = load_sent_ledger(ledger)

    assert alert_id(record) in sent
    assert unsent_records([record], sent) == []


def test_temporary_use_only_record_is_not_eligible_for_notification():
    record = {
        **_record(),
        "transaction_hits": "temporary_use|intent",
        "title": "Záměr pronájmu části pozemku pro filmování",
    }

    assert notification_records([record]) == []


def test_temporary_use_with_sale_stays_eligible_for_notification():
    record = {**_record(), "transaction_hits": "temporary_use|sale"}

    assert notification_records([record]) == [record]


def test_postmark_error_detail_redacts_token(monkeypatch):
    monkeypatch.setenv("POSTMARK_API_TOKEN", "secret-token")
    response = httpx.Response(422, json={"Message": "Invalid token secret-token"})

    assert _postmark_error_detail(response) == "Invalid token [redacted]"


def test_parse_recipients_accepts_commas_and_semicolons():
    assert parse_recipients("a@example.com, b@example.com; c@example.com") == [
        "a@example.com",
        "b@example.com",
        "c@example.com",
    ]


def test_build_email_message_contains_text_and_html_parts():
    message = build_digest([_record()])
    email_message = build_email_message(message, "sender@example.com", ["to@example.com"])

    assert email_message["From"] == "sender@example.com"
    assert email_message["To"] == "to@example.com"
    assert email_message["Subject"] == message.subject
    assert email_message.is_multipart()
    assert "Záměr prodeje pozemku" in email_message.get_body(("plain",)).get_content()
    assert "<table" in email_message.get_body(("html",)).get_content()
