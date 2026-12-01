from __future__ import annotations

from edesk.models import Notice, SourceConfig


def parse_rss(source: SourceConfig, payload: str) -> list[Notice]:
    """Placeholder parser for RSS sources."""
    _ = source
    _ = payload
    return []

