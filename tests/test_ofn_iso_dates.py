import pytest

from edesk.adapters.ofn_jsonld import _parse_datetime


@pytest.mark.parametrize(
    "value,expected",
    [
        ("2026-10-12", "2026-10-12T00:00:00+02:00"),
        ("2026-06-05", "2026-06-05T00:00:00+02:00"),
        ("2026-10-12T13:30:00Z", "2026-10-12T13:30:00+00:00"),
        ("12. 10. 2026", "2026-10-12T00:00:00+02:00"),
    ],
)
def test_iso_dates_preserve_month_and_day(value, expected):
    assert _parse_datetime(value, "Europe/Prague").isoformat() == expected
