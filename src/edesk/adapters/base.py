from __future__ import annotations

from typing import Protocol

from edesk.models import Notice, SourceConfig


class Adapter(Protocol):
    def collect(self, source: SourceConfig) -> list[Notice]:
        """Collect notices for one source."""

