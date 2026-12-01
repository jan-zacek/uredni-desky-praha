from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from edesk.models import AdapterKind, AttachmentMode, ConfigStatus, SourceConfig


class ConfigError(ValueError):
    """Raised when project configuration is invalid."""


def _merge_defaults(defaults: dict[str, Any], item: dict[str, Any]) -> dict[str, Any]:
    merged = dict(defaults)
    merged.update(item)
    return merged


def load_sources(path: str | Path) -> list[SourceConfig]:
    payload = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ConfigError("sources config must be a mapping")

    defaults = payload.get("defaults", {})
    raw_sources = payload.get("sources")
    if not isinstance(raw_sources, list):
        raise ConfigError("sources config must contain a sources list")

    sources = [_parse_source(_merge_defaults(defaults, item)) for item in raw_sources]
    source_ids = [source.source_id for source in sources]
    duplicates = sorted({source_id for source_id in source_ids if source_ids.count(source_id) > 1})
    if duplicates:
        raise ConfigError(f"duplicate source_id values: {', '.join(duplicates)}")
    return sources


def _parse_source(item: dict[str, Any]) -> SourceConfig:
    required = ["source_id", "name", "enabled", "config_status", "adapter", "landing_url"]
    missing = [key for key in required if key not in item]
    if missing:
        raise ConfigError(f"source is missing required keys: {', '.join(missing)}")

    enabled = bool(item["enabled"])
    if not enabled and not item.get("disabled_reason"):
        raise ConfigError(f"disabled source {item['source_id']} must include disabled_reason")

    return SourceConfig(
        source_id=str(item["source_id"]),
        name=str(item["name"]),
        enabled=enabled,
        config_status=ConfigStatus(str(item["config_status"])),
        adapter=AdapterKind(str(item["adapter"])),
        landing_url=str(item["landing_url"]),
        data_url=str(item["data_url"]) if item.get("data_url") else None,
        encoding=str(item.get("encoding", "utf-8")),
        timezone=str(item.get("timezone", "Europe/Prague")),
        timeout_seconds=int(item.get("timeout_seconds", 30)),
        ssl_verify=bool(item.get("ssl_verify", True)),
        min_expected_notices=int(item.get("min_expected_notices", 1)),
        attachment_mode=AttachmentMode(str(item.get("attachment_mode", AttachmentMode.PRIORITY.value))),
        notes=str(item.get("notes", "")),
        disabled_reason=str(item["disabled_reason"]) if item.get("disabled_reason") else None,
    )
