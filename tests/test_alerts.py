from edesk.alerts import evaluate_notice, load_priority_rules
from edesk.models import Notice


def test_real_estate_sale_is_urgent_alert():
    rules = load_priority_rules("config/priority_rules.yaml")
    notice = Notice(
        source_id="p4",
        source_name="Praha 4",
        title="Záměr prodeje pozemku parc. č. 123",
        notice_url="https://example.com/notice",
    )
    decision = evaluate_notice(notice, rules)
    assert decision.is_alert
    assert decision.is_urgent


def test_job_posting_is_not_alert():
    rules = load_priority_rules("config/priority_rules.yaml")
    notice = Notice(
        source_id="hmp",
        source_name="Hl. m. Praha",
        title="Výběrové řízení na pracovní pozici právník",
        notice_url="https://example.com/job",
    )
    decision = evaluate_notice(notice, rules)
    assert not decision.is_alert

