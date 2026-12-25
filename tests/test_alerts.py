from app.alerts import _matches_operator


def test_alert_eur_standard_operators():
    assert _matches_operator(80, "eq", 80)
    assert not _matches_operator(80, "ne", 80)
    assert _matches_operator(80, "gt", 79)
    assert _matches_operator(80, "gte", 80)
    assert _matches_operator(79, "lt", 80)
    assert _matches_operator(80, "lte", 80)


def test_alert_eur_between_operator_is_inclusive():
    assert _matches_operator(80, "between", 50, 80)
    assert not _matches_operator(81, "between", 50, 80)


def test_missing_form_value_does_not_match_condition():
    assert not _matches_operator(None, "eq", 80)
