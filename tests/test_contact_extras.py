from datetime import date
from decimal import Decimal
from types import SimpleNamespace as NS

from app import contact_extras as ce


def s(kind, item, qty, on):
    return NS(kind=kind, item=item, unit="g", qty=Decimal(qty), on=on)


def r(i, name, on, drawn, tickets, wins=()):
    return NS(raffle_id=i, name=name, on=on, drawn=drawn, tickets=tickets, wins=list(wins))


def test_stock_stats_groups_and_sorts():
    recs = [s("sale", "A", "2.5", date(2026, 12, 1)), s("sale", "A", "1", date(2026, 12, 2)),
            s("loan", "B", "10", date(2026, 12, 3)), s("purchase", "A", "5", date(2026, 11, 1))]
    out = ce.stock_stats(recs)
    assert [x["name"] for x in out["items"]] == ["B", "A"]
    a = out["items"][1]
    assert (a["sold"], a["sold_n"], a["received"], a["received_n"]) == (Decimal("3.5"), 2, Decimal("5"), 1)
    assert out["totals"] == {"sold": Decimal("3.5"), "loaned": Decimal("10"), "received": Decimal("5")}


def test_stock_stats_range():
    recs = [s("sale", "A", "2", date(2026, 12, 1)), s("sale", "A", "3", date(2026, 10, 1))]
    out = ce.stock_stats(recs, date(2026, 12, 1), date(2026, 12, 23))
    assert out["totals"]["sold"] == Decimal("2")


def test_raffle_stats_results():
    recs = [r(1, "X", date(2026, 12, 1), True, 3, ["Platz 1"]), r(2, "Y", date(2026, 12, 5), True, 1),
            r(3, "Z", date(2026, 12, 10), False, 2), r(4, "W", date(2026, 11, 1), True, 1, [""])]
    out = ce.raffle_stats(recs)
    assert (out["participated"], out["tickets"], out["won"], out["lost"], out["open"]) == (4, 7, 2, 1, 1)
    assert out["win_rate"] == 66.7
    assert [x["raffle_id"] for x in out["rows"]] == [3, 2, 1, 4]
    assert out["rows"][3]["prizes"] == []


def test_raffle_stats_empty_and_range():
    assert ce.raffle_stats([])["win_rate"] is None
    recs = [r(1, "X", date(2026, 10, 1), True, 1, ["P"]), r(2, "Y", date(2026, 12, 5), True, 1)]
    out = ce.raffle_stats(recs, date(2026, 12, 1), date(2026, 12, 23))
    assert (out["participated"], out["won"], out["lost"]) == (1, 0, 1)
