from datetime import date

from app.contact_views import resolve_range

T = date(2026, 12, 22)


def test_resolve_range():
    assert resolve_range("all", T) == (None, None)
    assert resolve_range("bogus", T) == (None, None)
    assert resolve_range("30", T) == (date(2026, 11, 23), date(2026, 12, 23))
    assert resolve_range("month", T) == (date(2026, 12, 1), date(2026, 12, 23))
    assert resolve_range("year", T) == (date(2026, 1, 1), date(2026, 12, 23))
