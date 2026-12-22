"""Bestand und Gewinnspiele je Kontakt (Phase 4). Rein, ohne DB-Zugriff."""
from decimal import Decimal


def _in_range(d, start, end):
    return (start is None or d >= start) and (end is None or d < end)


def stock_stats(records, start=None, end=None):
    """Artikel je Kontakt. records: Objekte mit kind (sale|purchase|loan), item, unit, qty (positiv), on.

    sale = Verkauf (Cashflow-Einnahme mit Artikel), purchase = Wareneingang vom Kontakt (Ausgabe mit Artikel),
    loan = verliehene Menge aus dem Bestand (Leihe).
    """
    items = {}
    for r in records:
        if not _in_range(r.on, start, end):
            continue
        it = items.setdefault(r.item, {"name": r.item, "unit": r.unit or "g",
                                       "sold": Decimal(0), "sold_n": 0, "loaned": Decimal(0), "loaned_n": 0,
                                       "received": Decimal(0), "received_n": 0})
        key = {"sale": "sold", "loan": "loaned", "purchase": "received"}[r.kind]
        it[key] += Decimal(r.qty)
        it[key + "_n"] += 1
    rows = sorted(items.values(), key=lambda x: (-(x["sold"] + x["loaned"]), x["name"].lower()))
    totals = {k: sum((x[k] for x in rows), Decimal(0)) for k in ("sold", "loaned", "received")}
    return {"items": rows, "totals": totals}


def raffle_stats(records, start=None, end=None):
    """Teilnahmen, Siege und Niederlagen. records: Objekte mit raffle_id, name, on, drawn, tickets, wins (Liste).

    Teilnahme = Verlosung mit mindestens einem Los (oder einem Gewinn). Sieg = Gewinn in einer ausgelosten Verlosung,
    Niederlage = ausgeloste Verlosung ohne Gewinn, offen = noch nicht ausgelost.
    """
    rows = []
    for r in sorted(records, key=lambda x: (x.on, x.raffle_id), reverse=True):
        if not _in_range(r.on, start, end):
            continue
        result = "won" if r.wins else ("lost" if r.drawn else "open")
        rows.append({"raffle_id": r.raffle_id, "name": r.name, "on": r.on, "tickets": r.tickets,
                     "result": result, "prizes": [p for p in r.wins if p]})
    won = sum(1 for x in rows if x["result"] == "won")
    lost = sum(1 for x in rows if x["result"] == "lost")
    return {"participated": len(rows), "tickets": sum(x["tickets"] for x in rows), "won": won, "lost": lost,
            "open": sum(1 for x in rows if x["result"] == "open"),
            "win_rate": round(won / (won + lost) * 100, 1) if won + lost else None, "rows": rows}
