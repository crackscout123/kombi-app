from datetime import date
from types import SimpleNamespace as NS

from app import contact_loans as cl

T = date(2026, 12, 22)


def loan(i, direction, d, principal, status, pays=()):
    e = NS(id=i, direction=direction, loan_date=d, principal_cents=principal, title=None,
           payments=[NS(paid_on=p) for p in pays])
    return e, NS(status=status, saldo=0 if status == "done" else principal)


def cash(i, d, amt):
    return NS(id=i, direction="in", amount_cents=amt, occurred_on=d)


def test_loan_list_open_before_and_days():
    rows = [loan(1, "take", date(2026, 12, 1), 100, "done", [date(2026, 12, 10)]),
            loan(2, "take", date(2026, 12, 5), 100, "open"),
            loan(3, "give", date(2026, 12, 6), 100, "open")]
    out = cl.loan_list(rows, T)
    assert [x["id"] for x in out] == [3, 2, 1]
    by = {x["id"]: x for x in out}
    assert by[1]["days"] == 9 and by[1]["closed"] and by[1]["open_before"] == 0
    assert by[2]["days"] == 17 and not by[2]["closed"] and by[2]["open_before"] == 1
    assert by[3]["open_before"] == 0


def test_series_ratio_and_gaps():
    rows = [loan(1, "take", date(2026, 10, 3), 100, "open"), loan(2, "take", date(2026, 10, 9), 200, "open"),
            loan(3, "give", date(2026, 12, 2), 500, "open")]
    cs_ = [cash(1, date(2026, 10, 4), 50), cash(2, date(2026, 12, 3), 70)]
    s = cl.series(cs_, rows, "month", T)
    assert [b["period"] for b in s] == [date(2026, 12, 1), date(2026, 11, 1), date(2026, 10, 1)]
    dec, nov, octo = s
    assert (octo["taken"], octo["taken_cents"], octo["income_count"], octo["ratio"]) == (2, 300, 1, 2.0)
    assert (nov["taken"], nov["income_count"], nov["ratio"]) == (0, 0, None)
    assert (dec["given"], dec["given_cents"], dec["income_cents"]) == (1, 500, 70)


def test_series_empty_and_limit():
    assert cl.series([], [], "month", T) == []
    s = cl.series([cash(1, date(2025, 1, 5), 10)], [], "month", T, limit=3)
    assert len(s) == 3 and s[0]["period"] == date(2026, 12, 1)
