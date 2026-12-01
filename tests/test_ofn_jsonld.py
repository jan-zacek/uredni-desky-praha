from edesk.adapters.ofn_jsonld import parse_ofn_jsonld
from edesk.models import AdapterKind, ConfigStatus, SourceConfig


def _source() -> SourceConfig:
    return SourceConfig(
        source_id="p4",
        name="Praha 4",
        enabled=True,
        config_status=ConfigStatus.ACTIVE,
        adapter=AdapterKind.OFN_JSONLD,
        landing_url="https://cztedeskaext.praha4.cz/eDeska/",
        data_url="https://cztedeskaext.praha4.cz/eDeska/opendata",
        encoding="utf-8",
        timezone="Europe/Prague",
        timeout_seconds=30,
        ssl_verify=True,
        min_expected_notices=1,
    )


def test_parse_praha_4_style_ofn_jsonld():
    payload = {
        "@context": "https://ofn.gov.cz/úřední-desky/2021-07-20/kontexty/úřední-deska.jsonld",
        "informace": [
            {
                "typ": ["Digitální objekt", "Informace na úřední desce"],
                "iri": "https://cztedeskaext.praha4.cz/eDeska/eDeskaDetail.jsp?detailId=23096",
                "url": "https://cztedeskaext.praha4.cz/eDeska/eDeskaDetail.jsp?detailId=23096",
                "název": {
                    "cs": "Zveřejnění podstatné náležitosti NS - Choceradská 2600, k. ú. Záběhlice"
                },
                "vyvěšení": {"typ": "Časový okamžik", "datum": "2026-06-05"},
                "relevantní_do": {"typ": "Časový okamžik", "datum": "2026-06-23"},
            }
        ],
    }

    notices = parse_ofn_jsonld(_source(), payload)

    assert len(notices) == 1
    assert notices[0].source_id == "p4"
    assert notices[0].title.startswith("Zveřejnění podstatné náležitosti")
    assert notices[0].published_at.year == 2026
    assert notices[0].valid_until.day == 23
    assert notices[0].document_urls == ()

