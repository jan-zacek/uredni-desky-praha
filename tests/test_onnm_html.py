from edesk import collect as collect_module
from edesk.adapters.html import extract_document_urls
from edesk.adapters.onnm import ONNM_AGENDA, parse_onnm_html
from edesk.collect import collect_source
from edesk.models import AdapterKind, AttachmentMode, ConfigStatus, RuntimeState, SourceConfig


def _source(min_expected_notices: int = 0) -> SourceConfig:
    return SourceConfig(
        source_id="mo-onnm",
        name="MO ONNM - aktuální nabídka nemovitého majetku",
        enabled=True,
        config_status=ConfigStatus.ACTIVE,
        adapter=AdapterKind.ONNM_HTML,
        landing_url="https://onnm.mo.gov.cz/nemovity-majetek/aktualni-nabidka",
        data_url="https://onnm.mo.gov.cz/nemovity-majetek/aktualni-nabidka",
        encoding="utf-8",
        timezone="Europe/Prague",
        timeout_seconds=30,
        ssl_verify=True,
        min_expected_notices=min_expected_notices,
        attachment_mode=AttachmentMode.ALL,
    )


def test_parse_onnm_listing_item():
    html = """
    <div class="paragraph paragraph--type--list">
      <article>
        <div class="detail">
          <h3><a href="/inzeraty/jince-pc-636-2">Jince - pozemek p.c. 636/2, k.u. Jince</a></h3>
          <ul class="inline">
            <li class="identifier">77250907</li>
            <li class="date"><i class="bi bi-calendar"></i>9.9.2025</li>
          </ul>
        </div>
      </article>
    </div>
    """

    notices = parse_onnm_html(_source(), html)

    assert len(notices) == 1
    assert notices[0].source_id == "mo-onnm"
    assert notices[0].title == "Jince - pozemek p.c. 636/2, k.u. Jince"
    assert notices[0].notice_url == "https://onnm.mo.gov.cz/inzeraty/jince-pc-636-2"
    assert notices[0].published_at.isoformat() == "2025-09-09T00:00:00+02:00"
    assert notices[0].agenda == ONNM_AGENDA
    assert notices[0].raw_hash


def test_parse_onnm_empty_listing():
    html = "<main><p>Nejsou k dispozici zadne polozky.</p></main>"

    assert parse_onnm_html(_source(), html) == []


def test_collect_source_accepts_empty_onnm_listing(monkeypatch):
    monkeypatch.setattr(collect_module, "fetch_text", lambda source: "<main>Nejsou k dispozici zadne polozky.</main>")
    monkeypatch.setattr(collect_module, "enrich_notice_details", lambda source, notices: notices)

    result = collect_source(_source(min_expected_notices=0))

    assert result["runtime_state"] == RuntimeState.SUCCESS
    assert result["notices"] == []


def test_onnm_detail_documents_are_extracted():
    html = """
    <section>
      <h2>dokumenty ke stazeni:</h2>
      <a href="/sites/onnm/files/2025-09/Text%20inzeratu.pdf">Text inzeratu.pdf</a>
      <a href="/kontakt">Kontakt</a>
    </section>
    """

    assert extract_document_urls("https://onnm.mo.gov.cz/inzeraty/jince-pc-636-2", html) == (
        "https://onnm.mo.gov.cz/sites/onnm/files/2025-09/Text%20inzeratu.pdf",
    )
