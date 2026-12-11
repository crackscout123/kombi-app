from datetime import date
from types import SimpleNamespace as N

from app import stats as st

T = date(2026, 12, 11)  # Freitag


def item(d, g, c, k="green"):
    return N(purchased_on=d, grams=g, total_cents=c, kind=k)


def cash(d, cid, a, kind=None, grams=None):
    return N(occurred_on=d, contact_id=cid, amount_cents=a, kind=kind, grams=grams)


def test_period_ranges():
    assert st.period_range("week", T) == (date(2026, 12, 7), date(2026, 12, 14))
    assert st.period_range("week", T, -1)[0] == date(2026, 11, 30)
    assert st.period_range("month", T, -1) == (date(2026, 11, 1), date(2026, 12, 1))
    assert st.period_range("month", date(2026, 1, 15), -1)[0] == date(2025, 12, 1)


def test_inventory_stats_avg_and_delta():
    items = [item(date(2026, 12, 8), 500, 5000), item(date(2026, 11, 20), 1000, 8000)]
    s = st.inventory_stats(items, T)["month"]
    assert s["cur"]["avg_kg"] == 10000 and s["prev"]["avg_kg"] == 8000
    assert s["delta_avg"] == 25.0 and s["delta_total"] == -37.5


def test_inventory_stats_without_previous_cycle():
    s = st.inventory_stats([item(T, 100, 1000)], T)["week"]
    assert s["delta_total"] is None and s["prev"]["avg_kg"] == 0


def test_stock_by_kind():
    s = st.stock_by_kind([item(T, 500, 5000, "green")], [cash(T, 1, 1000, "green", 120), cash(T, 1, 500)])
    assert s["green"]["stock"] == 380 and s["green"]["sold"] == 120 and s["brown"]["stock"] == 0


def test_cash_stats_per_person_and_top():
    e = [cash(T, 1, 3000), cash(T, 1, 1000), cash(T, 2, 2000)]
    d = st.cash_stats(e, T)["day"]["cur"]
    assert d["total"] == 6000 and d["people"] == 2 and d["per_person"] == 3000
    assert st.top_contacts(e, *st.period_range("day", T)) == [(1, 4000), (2, 2000)]


def test_top_contacts_limit():
    e = [cash(T, i, 100 * i) for i in range(1, 15)]
    top = st.top_contacts(e, *st.period_range("month", T), limit=10)
    assert len(top) == 10 and top[0] == (14, 1400)


def test_analysis_forecast_and_anomaly():
    e = [cash(date(2026, 9, 5), 1, 10000), cash(date(2026, 10, 5), 1, 10000),
         cash(date(2026, 11, 5), 1, 30000), cash(date(2026, 12, 5), 1, 11000)]
    i = [item(date(2026, 10, 2), 100, 4000)]
    a = st.analysis(e, i, T)
    assert a["forecast"]["revenue"] == round(11000 / 11 * 31)
    assert any("Umsatz" in n and "11/2026" in n for n in a["notes"])
    assert a["best_weekday"] is not None


def test_analysis_empty():
    a = st.analysis([], [], T)
    assert a["avg"]["revenue"] == 0 and a["best_weekday"] is None and a["margin"] is None


def test_limit_level():
    assert st.limit_level(100, 0) == "ok"
    assert st.limit_level(119, 150) == "ok"
    assert st.limit_level(120, 150) == "near"
    assert st.limit_level(150, 150) == "near"
    assert st.limit_level(151, 150) == "exceeded"


def test_lock():
    assert st.is_locked(True, None, T)
    assert st.is_locked(False, T, T)
    assert not st.is_locked(False, date(2026, 12, 10), T)
    assert not st.is_locked(False, None, T)
