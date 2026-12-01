from __future__ import annotations

import hashlib
from pathlib import Path

from edesk.models import RetentionClass


def sha256_bytes(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def blob_path(root: str | Path, sha256: str) -> Path:
    if len(sha256) < 2:
        raise ValueError("sha256 must contain at least two characters")
    return Path(root) / "blobs" / sha256[:2] / sha256


def derived_text_path(root: str | Path, sha256: str, kind: str = "text") -> Path:
    if kind not in {"text", "ocr"}:
        raise ValueError("kind must be text or ocr")
    return Path(root) / kind / f"{sha256}.txt"


def effective_retention(classes: list[RetentionClass]) -> RetentionClass:
    if RetentionClass.PERMANENT in classes:
        return RetentionClass.PERMANENT
    if RetentionClass.RETENTION_90D in classes:
        return RetentionClass.RETENTION_90D
    return RetentionClass.METADATA_ONLY

