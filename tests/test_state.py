from datetime import UTC, datetime

from edesk.models import Notice
from edesk.state import diff_notices, load_seen, merge_seen, write_delta, write_seen


def _notice(title: str = "Záměr prodeje pozemku") -> Notice:
    return Notice(
        source_id="p4",
        source_name="Praha 4",
        title=title,
        notice_url="https://example.com/detail?id=1",
        published_at=datetime(2026, 6, 5, tzinfo=UTC),
        raw_hash=title,
    )


def test_seen_state_makes_second_run_idempotent(tmp_path):
    state_path = tmp_path / "seen_notices.csv"
    notices = [_notice()]
    now = datetime(2026, 6, 5, tzinfo=UTC)

    first_seen = load_seen(state_path)
    first_changes = diff_notices(notices, first_seen, now=now)
    assert [change.change_type for change in first_changes] == ["new"]

    merged = merge_seen(notices, first_seen, now=now)
    write_seen(state_path, merged)
    second_seen = load_seen(state_path)

    assert diff_notices(notices, second_seen, now=now) == []


def test_delta_csv_contains_change_type_and_document_urls(tmp_path):
    notice = Notice(
        source_id="p4",
        source_name="Praha 4",
        title="Záměr prodeje pozemku",
        notice_url="https://example.com/detail?id=1",
        document_urls=("https://example.com/doc.pdf",),
        raw_hash="hash",
    )
    changes = diff_notices([notice], {})
    delta_path = tmp_path / "delta.csv"

    write_delta(delta_path, changes, {})

    text = delta_path.read_text(encoding="utf-8")
    assert "change_type" in text
    assert "https://example.com/doc.pdf" in text


def test_raw_hash_change_is_detected_as_changed():
    previous_notice = _notice("Záměr prodeje pozemku")
    seen = merge_seen([previous_notice], {})
    updated_notice = Notice(
        source_id=previous_notice.source_id,
        source_name=previous_notice.source_name,
        title=previous_notice.title,
        notice_url=previous_notice.notice_url,
        published_at=previous_notice.published_at,
        raw_hash="updated-document-set",
    )

    changes = diff_notices([updated_notice], seen)

    assert [change.change_type for change in changes] == ["changed"]
