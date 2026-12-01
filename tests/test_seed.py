import json

import openpyxl

from edesk.seed import merge_seen_state, read_legacy_excel, write_legacy_jsonl


def test_read_legacy_excel_normalizes_records(tmp_path):
    workbook_path = tmp_path / "legacy.xlsx"
    workbook = openpyxl.Workbook()
    worksheet = workbook.active
    worksheet.append(["MC", "url", "název", "Agenda", "Dokument", "vyvěšení", "relevantní_do"])
    worksheet.append(
        [
            "Praha 4",
            "https://example.com/detail?utm_source=x&id=1",
            "Záměr prodeje pozemku",
            "Odbor majetku",
            "https://example.com/doc.pdf",
            "2026-06-01 00:00:00",
            "2026-06-30 23:59:59",
        ]
    )
    worksheet.append(
        [
            "Praha 4",
            "https://example.com/no-doc",
            "Informace",
            "",
            "javascript:alert('x')",
            "2026-06-02 00:00:00",
            None,
        ]
    )
    workbook.save(workbook_path)

    records = list(read_legacy_excel(workbook_path, imported_at="2026-06-14T20:00:00+00:00"))

    assert len(records) == 2
    assert records[0].notice.source_id == "p4"
    assert records[0].notice.published_at.isoformat() == "2026-06-01T00:00:00+02:00"
    assert records[0].notice.valid_until.isoformat() == "2026-06-30T23:59:59+02:00"
    assert records[0].notice.document_urls == ("https://example.com/doc.pdf",)
    assert records[1].notice.document_urls == ()


def test_write_legacy_jsonl_and_merge_seen_state(tmp_path):
    workbook_path = tmp_path / "legacy.xlsx"
    output_path = tmp_path / "legacy.jsonl"
    state_path = tmp_path / "seen.csv"
    workbook = openpyxl.Workbook()
    worksheet = workbook.active
    worksheet.append(["MC", "url", "název", "Agenda", "Dokument", "vyvěšení", "relevantní_do"])
    worksheet.append(["Hl. m. Praha", "https://example.com/a", "Záměr prodeje pozemku", "", "", "2026-06-01", "2026-06-30"])
    workbook.save(workbook_path)

    records = list(read_legacy_excel(workbook_path, imported_at="2026-06-14T20:00:00+00:00"))
    write_legacy_jsonl(output_path, records)
    inserted, skipped = merge_seen_state(state_path, records)
    inserted_again, skipped_again = merge_seen_state(state_path, records)

    payload = json.loads(output_path.read_text(encoding="utf-8").splitlines()[0])
    assert payload["legacy_source"] == "powerautomate_excel_2026-0614_edesk_archiv"
    assert payload["notice_id"] == records[0].notice_id
    assert inserted == 1
    assert skipped == 0
    assert inserted_again == 0
    assert skipped_again == 1
