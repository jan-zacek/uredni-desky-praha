from pathlib import Path

from edesk.config import load_sources


def test_sources_config_loads():
    sources = load_sources(Path("config/sources.yaml"))
    assert len(sources) >= 24
    assert len({source.source_id for source in sources}) == len(sources)


def test_praha_16_is_disabled_with_reason():
    sources = {source.source_id: source for source in load_sources(Path("config/sources.yaml"))}
    p16 = sources["p16"]
    assert not p16.enabled
    assert p16.config_status.value == "broken"
    assert p16.disabled_reason


def test_attachment_modes_include_full_p4_archive():
    sources = {source.source_id: source for source in load_sources(Path("config/sources.yaml"))}

    assert sources["hmp"].attachment_mode.value == "priority"
    assert sources["p4"].attachment_mode.value == "all"


def test_onnm_source_is_enabled_with_empty_listing_allowed():
    sources = {source.source_id: source for source in load_sources(Path("config/sources.yaml"))}

    onnm = sources["mo-onnm"]
    assert onnm.enabled
    assert onnm.adapter.value == "onnm_html"
    assert onnm.min_expected_notices == 0
    assert onnm.attachment_mode.value == "all"
