from edesk.priority import classify_record, is_info_106_record, priority_records


def test_direct_sale_of_land_is_urgent():
    decision = classify_record({"title": "Záměr prodeje pozemku parc. č. 123"})

    assert decision.is_priority
    assert decision.is_urgent
    assert "sale" in decision.transaction_hits
    assert "land" in decision.real_estate_hits


def test_pronajmout_volne_byty_is_priority_not_urgent():
    decision = classify_record({"title": "Záměr pronajmout volné byty - 4. kolo 2026"})

    assert decision.is_priority
    assert not decision.is_urgent
    assert "lease" in decision.transaction_hits
    assert "unit" in decision.real_estate_hits


def test_pronajmu_nebytovych_prostor_matches_lease_stem():
    decision = classify_record({"title": "Zveřejnění záměru pronájmu nebytových prostor"})

    assert decision.is_priority
    assert "lease" in decision.transaction_hits


def test_pronajem_casti_pozemku_for_filming_is_temporary_use_not_lease():
    decision = classify_record({"title": "Pronájem části pozemku parc. č. 123 pro filmování"})

    assert not decision.is_priority
    assert decision.priority_level == "none"
    assert "temporary_use" in decision.transaction_hits
    assert "lease" not in decision.transaction_hits
    assert "land" in decision.real_estate_hits


def test_zamer_pronajmu_casti_pozemku_is_not_priority_even_with_intent():
    decision = classify_record({"title": "Záměr pronájmu části pozemku parc. č. 123"})

    assert not decision.is_priority
    assert "temporary_use" in decision.transaction_hits
    assert "intent" in decision.transaction_hits
    assert "lease" not in decision.transaction_hits
    assert "land" in decision.real_estate_hits


def test_pronajem_pozemku_without_casti_stays_lease():
    decision = classify_record({"title": "Záměr pronájmu pozemku parc. č. 123"})

    assert decision.is_priority
    assert "lease" in decision.transaction_hits
    assert "temporary_use" not in decision.transaction_hits
    assert "land" in decision.real_estate_hits


def test_priority_records_filters_non_real_estate_rows():
    records = [
        {"title": "Záměr pronájmu nebytových prostor"},
        {"title": "Pronájem části pozemku parc. č. 123 pro filmování"},
        {"title": "Výběrové řízení na pracovní pozici"},
    ]

    selected = priority_records(records)

    assert len(selected) == 1
    assert selected[0]["priority_level"] == "priority"


def test_info_106_record_is_detected_but_can_still_be_classified():
    record = {
        "title": "Odpověď na žádost o informace dle zákona č. 106/1999 Sb. - prodej pozemku",
    }

    decision = classify_record(record)

    assert is_info_106_record(record)
    assert decision.is_priority
    assert "sale" in decision.transaction_hits
