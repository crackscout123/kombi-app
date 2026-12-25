from datetime import date
from types import SimpleNamespace as NS

from app import contact_stats as cs

T = date(2026, 12, 22)


def cash(i, d, amt, direction="in"):
    return NS(id=i, direction=direction, amount_cents=amt, occurred_on=d)


def loan(i, direction, d, principal, status, pays=(), sur=0, osur=0, saldo=0, rep=0):
    e = NS(id=i, direction=direction, loan_date=d, principal_cents=principal,
           payments=[NS(paid_on=p) for p in pays])
    r = NS(status=status, surcharge_total=sur, open_surcharge=osur, saldo=saldo, repaid_total=rep)
    return e, r


def test_flow_month_with_gap():
    es = [cash(1, date(2026, 10, 5), 1000), cash(2, date(2026, 12, 1), 500)]
    f = cs.flow_stats(es, "in", "month", T)
    assert (f["total"], f["count"], f["periods"]) == (1500, 2, 3)
    assert (f["avg"], f["min"], f["max"]) == (500, 0, 1000)
    assert f["max_period"] == date(2026, 10, 1)


def test_flow_week_and_empty():
    assert cs.flow_stats([], "in", "week", T)["periods"] == 0
    es = [cash(1, date(2026, 12, 21), 200)]
    f = cs.flow_stats(es, "in", "week", T)
    assert f["periods"] == 1 and f["avg"] == 200


def test_flow_direction_filter_and_range():
    es = [cash(1, date(2026, 12, 1), 100, "out"), cash(2, date(2026, 12, 2), 300), cash(3, date(2026, 11, 2), 900)]
    assert cs.flow_stats(es, "out", "month", T)["total"] == 100
    f = cs.flow_stats(es, "in", "month", T, start=date(2026, 12, 1), end=date(2027, 1, 1))
    assert f["total"] == 300


def test_sales_excludes_repayments():
    es = [cash(1, date(2026, 12, 1), 100), cash(2, date(2026, 12, 2), 100), cash(3, date(2026, 12, 3), 5, "out")]
    assert cs.sales_count(es, {2}) == 1


def test_close_duration_and_fees():
    rows = [loan(1, "give", date(2026, 12, 1), 5000, "done", [date(2026, 12, 8)], sur=300, osur=0, rep=5300),
            loan(2, "give", date(2026, 12, 10), 2000, "open", sur=100, osur=100, saldo=2100)]
    ls = cs.loan_stats(rows, T)["give"]
    assert ls["duration"] == {"closed": 1, "avg_days": 7.0, "min_days": 7, "max_days": 7}
    assert (ls["principal"], ls["open"], ls["fee_accrued"], ls["fee_earned"]) == (7000, 1, 400, 300)


def test_overlap():
    rows = [loan(1, "take", date(2026, 12, 1), 100, "done", [date(2026, 12, 10)]),
            loan(2, "take", date(2026, 12, 5), 100, "open"),
            loan(3, "take", date(2026, 12, 12), 100, "open")]
    o = cs.overlap_stats(rows, T)
    assert (o["loans"], o["with_open_before"], o["share"]) == (3, 2, 100.0)
    rows2 = [loan(1, "take", date(2026, 12, 1), 100, "done", [date(2026, 12, 3)]),
             loan(2, "take", date(2026, 12, 5), 100, "open")]
    assert cs.overlap_stats(rows2, T)["with_open_before"] == 0
    assert cs.overlap_stats(rows2[:1], T)["share"] is None


def test_ratio_and_summary():
    assert cs.loan_income_ratio(2, 4)["ratio"] == 0.5
    assert cs.loan_income_ratio(2, 0)["ratio"] is None
    es = [cash(1, date(2026, 12, 1), 700)]
    rows = [loan(1, "take", date(2026, 12, 1), 100, "open"), loan(2, "give", date(2026, 12, 2), 900, "open", sur=50, osur=50)]
    s = cs.contact_summary(es, rows, set(), T)
    assert s["total_income"] == 700 and s["total_lent"] == 900 and s["loans_total"] == 2
    assert s["sales"] == 1 and s["fee_earned"] == 0 and s["fee_accrued"] == 50


def test_summary_subtracts_repayments_from_cashflow_income():
    es = [
        cash(1, date(2026, 12, 1), 410),
        cash(2, date(2026, 12, 2), 60),
    ]
    s = cs.contact_summary(es, [], {2}, T)
    assert s["repaid_loans"] == 60
    assert s["income"]["total"] == 470
    assert s["income_adjusted"] == 410
