from __future__ import annotations

import argparse
import csv
import json
import os
import smtplib
import sys
from dataclasses import dataclass
from datetime import UTC, datetime
from email.message import EmailMessage
from email.utils import formatdate, make_msgid
from pathlib import Path
from typing import Iterable

import httpx


LEDGER_FIELDS = ["alert_id", "notice_id", "priority_level", "sent_at", "title", "notice_url"]
TEMPORARY_USE_NON_NOTIFY_KEYS = {"temporary_use", "intent"}


class NotificationSendError(RuntimeError):
    pass


@dataclass(frozen=True)
class Message:
    subject: str
    text_body: str
    html_body: str
    record_count: int


def load_priority_csv(path: str | Path) -> list[dict]:
    file_path = Path(path)
    if not file_path.exists():
        return []
    with file_path.open("r", encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def load_sent_ledger(path: str | Path) -> set[str]:
    file_path = Path(path)
    if not file_path.exists():
        return set()
    with file_path.open("r", encoding="utf-8", newline="") as handle:
        return {row["alert_id"] for row in csv.DictReader(handle) if row.get("alert_id")}


def alert_id(record: dict) -> str:
    notice_id = record.get("notice_id") or record.get("notice_url") or record.get("title")
    return f"{record.get('priority_level', 'priority')}:{notice_id}"


def unsent_records(records: Iterable[dict], sent_alert_ids: set[str]) -> list[dict]:
    return [record for record in records if alert_id(record) not in sent_alert_ids]


def notification_records(records: Iterable[dict]) -> list[dict]:
    return [record for record in records if not _is_temporary_use_only(record)]


def split_messages(records: list[dict]) -> tuple[Message | None, list[Message]]:
    if not records:
        return None, []
    digest = build_digest(records)
    urgent_messages = [build_urgent(record) for record in records if record.get("priority_level") == "urgent"]
    return digest, urgent_messages


def build_digest(records: list[dict]) -> Message:
    subject = f"Úřední desky: {len(records)} prioritní záznam(y)"
    lines = ["Prioritní záznamy z úředních desek:", ""]
    html_rows = []
    for index, record in enumerate(records, start=1):
        title = record.get("title", "")
        url = record.get("notice_url", "")
        level = record.get("priority_level", "priority")
        hits = ", ".join(filter(None, [record.get("transaction_hits", ""), record.get("real_estate_hits", "")]))
        lines.extend([f"{index}. [{level}] {title}", f"   {url}", f"   Signály: {hits}", ""])
        html_rows.append(
            "<tr>"
            f"<td>{index}</td>"
            f"<td>{_html_escape(level)}</td>"
            f"<td><a href=\"{_html_escape(url)}\">{_html_escape(title)}</a></td>"
            f"<td>{_html_escape(hits)}</td>"
            "</tr>"
        )
    html_body = (
        "<h1>Prioritní záznamy z úředních desek</h1>"
        "<table border=\"1\" cellspacing=\"0\" cellpadding=\"6\">"
        "<thead><tr><th>#</th><th>Úroveň</th><th>Záznam</th><th>Signály</th></tr></thead>"
        f"<tbody>{''.join(html_rows)}</tbody></table>"
    )
    return Message(subject, "\n".join(lines), html_body, len(records))


def build_urgent(record: dict) -> Message:
    title = record.get("title", "")
    url = record.get("notice_url", "")
    subject = f"URGENT úřední deska: {title[:120]}"
    text_body = "\n".join(
        [
            "Urgentní prioritní záznam:",
            "",
            title,
            url,
            "",
            f"Transakční signály: {record.get('transaction_hits', '')}",
            f"Nemovitostní signály: {record.get('real_estate_hits', '')}",
        ]
    )
    html_body = (
        "<h1>Urgentní prioritní záznam</h1>"
        f"<p><a href=\"{_html_escape(url)}\">{_html_escape(title)}</a></p>"
        f"<p>Transakční signály: {_html_escape(record.get('transaction_hits', ''))}</p>"
        f"<p>Nemovitostní signály: {_html_escape(record.get('real_estate_hits', ''))}</p>"
    )
    return Message(subject, text_body, html_body, 1)


def append_sent_ledger(path: str | Path, records: list[dict], sent_at: datetime | None = None) -> None:
    if not records:
        return
    timestamp = (sent_at or datetime.now(UTC)).isoformat()
    file_path = Path(path)
    file_path.parent.mkdir(parents=True, exist_ok=True)
    exists = file_path.exists()
    with file_path.open("a", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=LEDGER_FIELDS)
        if not exists:
            writer.writeheader()
        for record in records:
            writer.writerow(
                {
                    "alert_id": alert_id(record),
                    "notice_id": record.get("notice_id", ""),
                    "priority_level": record.get("priority_level", ""),
                    "sent_at": timestamp,
                    "title": record.get("title", ""),
                    "notice_url": record.get("notice_url", ""),
                }
            )


def send_postmark(message: Message, api_token: str, sender: str, recipient: str) -> None:
    payload = {
        "From": sender,
        "To": recipient,
        "Subject": message.subject,
        "TextBody": message.text_body,
        "HtmlBody": message.html_body,
        "MessageStream": "outbound",
    }
    with httpx.Client(timeout=30) as client:
        response = client.post(
            "https://api.postmarkapp.com/email",
            headers={"X-Postmark-Server-Token": api_token, "Accept": "application/json"},
            json=payload,
        )
        try:
            response.raise_for_status()
        except httpx.HTTPStatusError as exc:
            detail = _postmark_error_detail(response)
            raise NotificationSendError(f"Postmark rejected email ({response.status_code}): {detail}") from exc


def send_smtp(
    message: Message,
    host: str,
    port: int,
    username: str | None,
    password: str | None,
    sender: str,
    recipient: str,
    security: str = "starttls",
) -> None:
    recipients = parse_recipients(recipient)
    if not recipients:
        raise NotificationSendError("SMTP recipient list is empty")
    if (username and password is None) or (password and not username):
        raise NotificationSendError("SMTP username and password must be configured together")

    email_message = build_email_message(message, sender, recipients)
    security_mode = (security or "starttls").lower()

    try:
        if security_mode == "ssl":
            with smtplib.SMTP_SSL(host, port, timeout=30) as smtp:
                _smtp_login(smtp, username, password)
                smtp.send_message(email_message)
        elif security_mode == "starttls":
            with smtplib.SMTP(host, port, timeout=30) as smtp:
                smtp.ehlo()
                smtp.starttls()
                smtp.ehlo()
                _smtp_login(smtp, username, password)
                smtp.send_message(email_message)
        elif security_mode == "none":
            with smtplib.SMTP(host, port, timeout=30) as smtp:
                _smtp_login(smtp, username, password)
                smtp.send_message(email_message)
        else:
            raise NotificationSendError(f"Unsupported SMTP security mode: {security}")
    except (OSError, smtplib.SMTPException) as exc:
        detail = _redact_known_secrets(str(exc))
        raise NotificationSendError(f"SMTP rejected email: {detail}") from exc


def send_configured(message: Message) -> None:
    provider = (os.environ.get("EMAIL_PROVIDER") or "postmark").strip().lower()
    sender = _required_env("ALERT_EMAIL_FROM")
    recipient = _required_env("ALERT_EMAIL_TO")

    if provider == "postmark":
        send_postmark(message, _required_env("POSTMARK_API_TOKEN"), sender, recipient)
    elif provider == "smtp":
        security = os.environ.get("SMTP_SECURITY") or "starttls"
        port = _smtp_port(os.environ.get("SMTP_PORT"), security)
        send_smtp(
            message,
            host=_required_env("SMTP_HOST"),
            port=port,
            username=os.environ.get("SMTP_USERNAME") or None,
            password=os.environ.get("SMTP_PASSWORD") or None,
            sender=sender,
            recipient=recipient,
            security=security,
        )
    else:
        raise NotificationSendError(f"Unsupported email provider: {provider}")


def build_email_message(message: Message, sender: str, recipients: list[str]) -> EmailMessage:
    email_message = EmailMessage()
    email_message["From"] = sender
    email_message["To"] = ", ".join(recipients)
    email_message["Subject"] = message.subject
    email_message["Date"] = formatdate(localtime=False)
    if "@" in sender:
        email_message["Message-ID"] = make_msgid(domain=sender.rsplit("@", 1)[1])
    else:
        email_message["Message-ID"] = make_msgid()
    email_message.set_content(message.text_body)
    email_message.add_alternative(message.html_body, subtype="html")
    return email_message


def parse_recipients(value: str) -> list[str]:
    return [item.strip() for chunk in value.split(";") for item in chunk.split(",") if item.strip()]


def _smtp_login(smtp: smtplib.SMTP, username: str | None, password: str | None) -> None:
    if username:
        smtp.login(username, password or "")


def _smtp_port(value: str | None, security: str) -> int:
    if value:
        try:
            return int(value)
        except ValueError as exc:
            raise NotificationSendError(f"Invalid SMTP_PORT: {value}") from exc
    return 465 if (security or "").lower() == "ssl" else 587


def _required_env(name: str) -> str:
    value = os.environ.get(name)
    if not value:
        raise NotificationSendError(f"Missing required environment variable: {name}")
    return value


def _postmark_error_detail(response: httpx.Response) -> str:
    try:
        data = response.json()
    except ValueError:
        detail = response.text.strip()
    else:
        if isinstance(data, dict):
            detail = str(data.get("Message") or data.get("message") or data)
        else:
            detail = str(data)

    return _redact_known_secrets(detail)[:500] if detail else "no response body"


def _redact_known_secrets(detail: str) -> str:
    redacted = detail
    for name in ("POSTMARK_API_TOKEN", "SMTP_PASSWORD"):
        secret = os.environ.get(name)
        if secret:
            redacted = redacted.replace(secret, "[redacted]")
    return redacted


def _html_escape(value: object) -> str:
    return (
        str(value)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def _is_temporary_use_only(record: dict) -> bool:
    transaction_hits = _split_hits(record.get("transaction_hits"))
    if "temporary_use" not in transaction_hits:
        return False
    return not (transaction_hits - TEMPORARY_USE_NON_NOTIFY_KEYS)


def _split_hits(value: object) -> set[str]:
    text = str(value or "").replace(",", "|")
    return {part.strip() for chunk in text.split("|") for part in chunk.split() if part.strip()}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Odeslání prioritních notifikací")
    parser.add_argument("--priority-csv", required=True, help="CSV z edesk.priority")
    parser.add_argument("--ledger", required=True, help="CSV ledger odeslaných alertů")
    parser.add_argument("--dry-run", action="store_true", help="Neodesílat e-mail a nezapisovat ledger")
    parser.add_argument("--mark-sent", action="store_true", help="Zapsat ledger bez odeslání e-mailu")
    parser.add_argument("--write-ledger", action="store_true", help="Zapsat ledger po úspěšném odeslání")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    records = load_priority_csv(args.priority_csv)
    eligible_records = notification_records(records)
    sent = load_sent_ledger(args.ledger)
    pending = unsent_records(eligible_records, sent)
    digest, urgent_messages = split_messages(pending)
    messages = ([digest] if digest else []) + urgent_messages

    if args.mark_sent and pending:
        append_sent_ledger(args.ledger, pending)
    elif not args.dry_run and messages:
        for message in messages:
            try:
                send_configured(message)
            except NotificationSendError as exc:
                print(str(exc), file=sys.stderr)
                return 1
        if args.write_ledger:
            append_sent_ledger(args.ledger, pending)

    summary = {
        "records_total": len(records),
        "suppressed_temporary_use": len(records) - len(eligible_records),
        "already_sent": len(eligible_records) - len(pending),
        "pending": len(pending),
        "messages": len(messages),
        "urgent_messages": len(urgent_messages),
        "dry_run": args.dry_run,
        "subjects": [message.subject for message in messages],
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
