from datetime import date

from app.main import countdown_info


def test_countdown_future_calculates_total_and_parts():
    result = countdown_info("2027-01-20", date(2026, 12, 25))
    assert result is not None
    assert result["total_days"] == 26
    assert result["months"] == 0
    assert result["weeks"] == 3
    assert result["days"] == 5


def test_countdown_expired_and_missing():
    assert countdown_info("2026-12-24", date(2026, 12, 25))["expired"]
    assert countdown_info("", date(2026, 12, 25)) is None
