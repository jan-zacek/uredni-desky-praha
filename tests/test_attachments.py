from edesk.attachments import blob_path, effective_retention, sha256_bytes
from edesk.models import RetentionClass


def test_blob_path_is_content_addressed():
    digest = sha256_bytes(b"test")
    assert str(blob_path("attachments", digest)).endswith(f"attachments\\blobs\\{digest[:2]}\\{digest}") or str(
        blob_path("attachments", digest)
    ).endswith(f"attachments/blobs/{digest[:2]}/{digest}")


def test_effective_retention_keeps_permanent_reference():
    assert (
        effective_retention([RetentionClass.RETENTION_90D, RetentionClass.PERMANENT])
        == RetentionClass.PERMANENT
    )

