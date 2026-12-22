"""Leihen-Verlauf je Kontakt (Phase 3): Einzelliste und Zeitreihe. Rein, ohne DB-Zugriff."""
from datetime import timedelta
from typing import Optional

from .contact_stats import _next, closed_on, period_start


def loan_list(rows, today):
    """Einzelne Leihen, neueste zuerst. rows: [(entry, result)].

    open_before = fruehere Leihen derselben Richtung, die am Leihdatum noch offen waren.
    days = Dauer bis Abschluss, bei offenen Leihen bis heute.
    """
    ordered = sorted(rows, key=lambda t: (t[0].loan_date, t[0].id))
    info = [(e, r, closed_on(e, r)) for e, r in ordered]
    out = []
    for i, (e, r, c) in enumerate(info):
        before = sum(1 for p, _, pc in info[:i]
                     if p.direction == e.direction and p.loan_date < e.loan_date and (pc is None or pc >= e.loan_date))
        end = c or today
        out.append({"id": e.id, "direction": e.direction, "loan_date": e.loan_date, "title": getattr(e, "title", None),
                    "principal": e.principal_cents, "status": r.status, "saldo": r.saldo, "closed_on": c,
                    "days": max(0, (end - e.loan_date).days), "closed": c is not None, "open_before": before})
    out.reverse()
    return out


def series(cash, rows, kind, today, start=None, end=None, limit: Optional[int] = 24):
    """Zeitreihe je Woche/Monat: neue Leihen (gegeben/genommen), Einnahmen und Verhaeltnis Leihen genommen je Einnahme.

    Zeitraeume ohne Ereignis erscheinen mit 0. Neueste zuerst, hoechstens `limit` Zeitraeume.
    """
    inc = [e for e in cash if e.direction == "in" and (start is None or e.occurred_on >= start)
           and (end is None or e.occurred_on < end)]
    dates = [e.loan_date for e, _ in rows] + [e.occurred_on for e in inc]
    if not dates:
        return []
    first = period_start(min(dates), kind)
    last = max(period_start((end - timedelta(days=1)) if end else today, kind), period_start(max(dates), kind))
    buckets, cur = {}, first
    while cur <= last:
        buckets[cur] = {"period": cur, "given": 0, "taken": 0, "given_cents": 0, "taken_cents": 0,
                        "income_count": 0, "income_cents": 0}
        cur = _next(cur, kind)
    for e, _ in rows:
        b = buckets[period_start(e.loan_date, kind)]
        k = "given" if e.direction == "give" else "taken"
        b[k] += 1
        b[k + "_cents"] += e.principal_cents
    for e in inc:
        b = buckets[period_start(e.occurred_on, kind)]
        b["income_count"] += 1
        b["income_cents"] += e.amount_cents
    out = list(buckets.values())
    for b in out:
        b["ratio"] = round(b["taken"] / b["income_count"], 2) if b["income_count"] else None
    out.reverse()
    return out[:limit] if limit else out
