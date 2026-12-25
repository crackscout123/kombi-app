"""Kontakt-Statistiken: reine Auswertungsfunktionen ohne DB-Zugriff (Ganzzahl-Cent).

Eingaben sind einfache Objekte mit den Feldern der Modelle (CashEntry, Entry, Payment) bzw. dem
Ergebnis von engine.compute. Phase 1: Summen, Durchschnitt/Min/Max je Woche/Monat, Leihen-Kennzahlen.
"""
from datetime import date, timedelta
from typing import Iterable, Optional, Set

PERIODS = ("week", "month")


def period_start(d: date, kind: str) -> date:
    if kind == "week":
        return d - timedelta(days=d.weekday())
    if kind == "month":
        return d.replace(day=1)
    raise ValueError(f"Unbekannter Zeitraum: {kind}")


def _next(s: date, kind: str) -> date:
    if kind == "week":
        return s + timedelta(days=7)
    return (s.replace(day=28) + timedelta(days=4)).replace(day=1)


def _empty_flow():
    return {"total": 0, "count": 0, "periods": 0, "avg": 0, "min": 0, "max": 0, "max_period": None}


def flow_stats(entries: Iterable, direction: str, kind: str, today: date,
               start: Optional[date] = None, end: Optional[date] = None, exclude_ids: Optional[Set[int]] = None) -> dict:
    """Summe, Anzahl sowie Durchschnitt/Min/Max je Woche bzw. Monat fuer Cashflow-Eintraege einer Richtung.

    Zeitraeume ohne Eintrag zaehlen als 0, und zwar vom ersten Eintrag bis einschliesslich heute (bzw. `end`).
    `start`/`end` sind ein halboffenes Intervall [start, end) fuer den Zeitraumfilter.
    """
    skip = exclude_ids or set()
    sel = [e for e in entries if e.direction == direction and getattr(e, "id", None) not in skip
           and (start is None or e.occurred_on >= start) and (end is None or e.occurred_on < end)]
    if not sel:
        return _empty_flow()
    sums = {}
    for e in sel:
        k = period_start(e.occurred_on, kind)
        sums[k] = sums.get(k, 0) + e.amount_cents
    first, last = min(sums), period_start((end - timedelta(days=1)) if end else today, kind)
    last = max(last, max(sums))
    values, cur = [], first
    while cur <= last:
        values.append((cur, sums.get(cur, 0)))
        cur = _next(cur, kind)
    total = sum(sums.values())
    best = max(values, key=lambda kv: (kv[1], kv[0]))
    return {"total": total, "count": len(sel), "periods": len(values), "avg": round(total / len(values)),
            "min": min(v for _, v in values), "max": best[1], "max_period": best[0]}


def sales_count(entries: Iterable, repayment_ids: Set[int]) -> int:
    """Verkaeufe = Einnahmen ohne Tilgungen verliehener Leihen (payment_cash_links)."""
    return sum(1 for e in entries if e.direction == "in" and e.id not in repayment_ids)


def closed_on(entry, result) -> Optional[date]:
    """Abschlussdatum = letztes Tilgungsdatum, wenn die Leihe erledigt ist."""
    if result.status != "done" or not entry.payments:
        return None
    return max(p.paid_on for p in entry.payments)


def close_duration(rows, today: date) -> dict:
    """Dauer (Tage) von Leihdatum bis Abschluss ueber alle erledigten Leihen. rows: [(entry, result)]."""
    days = []
    for e, r in rows:
        c = closed_on(e, r)
        if c:
            days.append(max(0, (c - e.loan_date).days))
    if not days:
        return {"closed": 0, "avg_days": None, "min_days": None, "max_days": None}
    return {"closed": len(days), "avg_days": round(sum(days) / len(days), 1), "min_days": min(days), "max_days": max(days)}


def overlap_stats(rows, today: date) -> dict:
    """Wie oft wurde eine neue Leihe aufgenommen, solange eine fruehere noch offen war?

    Offen am Tag X: Leihdatum < X und (nicht erledigt oder Abschluss >= X). Gezaehlt wird je Leihe ab der zweiten.
    """
    ordered = sorted(rows, key=lambda t: (t[0].loan_date, t[0].id))
    info = [(e, closed_on(e, r)) for e, r in ordered]
    overlaps = 0
    for i, (e, _) in enumerate(info):
        if any(p.loan_date < e.loan_date and (pc is None or pc >= e.loan_date) for p, pc in info[:i]):
            overlaps += 1
    n = len(info)
    return {"loans": n, "with_open_before": overlaps,
            "share": round(overlaps / (n - 1) * 100, 1) if n > 1 else None}


def loan_stats(rows, today: date) -> dict:
    """Leihen-Kennzahlen je Richtung. rows: [(entry, result)] eines Kontakts."""
    out = {}
    for direction in ("give", "take"):
        sel = [(e, r) for e, r in rows if e.direction == direction]
        out[direction] = {
            "count": len(sel), "principal": sum(e.principal_cents for e, _ in sel),
            "open": sum(1 for _, r in sel if r.status != "done"),
            "saldo": sum(r.saldo for _, r in sel),
            "repaid": sum(r.repaid_total for _, r in sel),
            "fee_accrued": sum(r.surcharge_total for _, r in sel),
            "fee_earned": sum(r.surcharge_total - r.open_surcharge for _, r in sel),
            "duration": close_duration(sel, today), "overlap": overlap_stats(sel, today),
        }
    return out


def loan_income_ratio(loans_taken: int, income_count: int) -> dict:
    """Vergleich: Anzahl genommener Leihen zu Anzahl Cashflow-Einnahmen des Kontakts."""
    return {"loans": loans_taken, "income": income_count,
            "ratio": round(loans_taken / income_count, 2) if income_count else None}


def contact_summary(cash, rows, repayment_ids: Set[int], today: date, kind: str = "month",
                    start: Optional[date] = None, end: Optional[date] = None) -> dict:
    """Alles fuer einen Kontakt. cash: CashEntry-Liste, rows: [(Entry, Result)] des Kontakts."""
    ls = loan_stats(rows, today)
    inc = flow_stats(cash, "in", kind, today, start, end)
    repaid_entries = [e for e in cash if e.direction == "in" and e.id in repayment_ids
                      and (start is None or e.occurred_on >= start)
                      and (end is None or e.occurred_on < end)]
    repaid_loans = sum(e.amount_cents for e in repaid_entries)
    sales = sales_count([e for e in cash if (start is None or e.occurred_on >= start) and (end is None or e.occurred_on < end)],
                        repayment_ids)
    return {"income": inc, "expense": flow_stats(cash, "out", kind, today, start, end),
            "repaid_loans": repaid_loans, "income_adjusted": inc["total"] - repaid_loans,
            "sales": sales, "loans": ls, "ratio": loan_income_ratio(ls["take"]["count"], inc["count"]),
            "total_income": inc["total"], "total_lent": ls["give"]["principal"],
            "fee_earned": ls["give"]["fee_earned"], "fee_accrued": ls["give"]["fee_accrued"],
            "loans_total": ls["give"]["count"] + ls["take"]["count"]}
