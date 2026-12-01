from datetime import UTC, datetime

from edesk.dedupe import fallback_notice_id, notice_id
from edesk.models import Notice


def test_notice_id_uses_canonical_url():
    first = Notice(source_id="p4", source_name="Praha 4", title="Test", notice_url="https://example.com/a?utm_source=x")
    second = Notice(source_id="p4", source_name="Praha 4", title="Test", notice_url="https://example.com/a")
    assert notice_id(first) == notice_id(second)


def test_fallback_notice_id_is_stable():
    published = datetime(2026, 6, 5, tzinfo=UTC)
    first = fallback_notice_id("p4", "Záměr prodeje pozemku", published, "https://example.com/doc.pdf?sid=1")
    second = fallback_notice_id("p4", "  záměr   prodeje pozemku ", published, "https://example.com/doc.pdf")
    assert first == second

