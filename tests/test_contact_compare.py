from types import SimpleNamespace as NS

from app import contact_compare as cc


def row(i, name, **kw):
    base = dict(id=i, name=name, income=0, sales=0, lent=0, taken=0, loans=0, ratio=None, avg_days=None,
                fee_earned=0, fee_accrued=0, raffles=0, won=0, lost=0, win_rate=None)
    base.update(kw)
    return base


def test_avg_close_days_weighted():
    ls = {"give": {"duration": {"closed": 1, "avg_days": 10.0}}, "take": {"duration": {"closed": 3, "avg_days": 2.0}}}
    assert cc.avg_close_days(ls) == 4.0
    none = {"give": {"duration": {"closed": 0, "avg_days": None}}, "take": {"duration": {"closed": 0, "avg_days": None}}}
    assert cc.avg_close_days(none) is None


def test_build_row():
    ls = {"give": {"duration": {"closed": 0, "avg_days": None}}, "take": {"principal": 700, "duration": {"closed": 0, "avg_days": None}}}
    s = {"loans": ls, "total_income": 5, "sales": 2, "total_lent": 9, "loans_total": 3, "ratio": {"ratio": 0.5},
         "fee_earned": 1, "fee_accrued": 2}
    r = cc.build_row(7, "Max", s, {"participated": 4, "won": 1, "lost": 2, "win_rate": 33.3})
    assert (r["id"], r["taken"], r["ratio"], r["raffles"], r["win_rate"], r["avg_days"]) == (7, 700, 0.5, 4, 33.3, None)


def test_sort_none_last_and_ties():
    rows = [row(1, "b", ratio=2.0), row(2, "a", ratio=None), row(3, "c", ratio=5.0), row(4, "A2", ratio=2.0)]
    assert [r["id"] for r in cc.sort_rows(rows, "ratio", True)] == [3, 4, 1, 2]
    assert [r["id"] for r in cc.sort_rows(rows, "ratio", False)] == [4, 1, 3, 2]
    assert [r["id"] for r in cc.sort_rows(rows, "name", False)] == [2, 4, 1, 3]
    assert [r["id"] for r in cc.sort_rows(rows, "bogus", True)] == [r["id"] for r in cc.sort_rows(rows, "income", True)]


def test_totals():
    rows = [row(1, "a", income=100, won=1), row(2, "b", income=50, won=2)]
    t = cc.totals(rows)
    assert (t["income"], t["won"], t["lent"]) == (150, 3, 0)
