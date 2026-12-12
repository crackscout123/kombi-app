"""Reine Auswertungsfunktionen (ohne DB-Zugriff) für Inventar, Cashflow, Analyse und Max-Kombi."""
from collections import defaultdict
from datetime import timedelta

KINDS = {"green": "Grün", "brown": "Braun", "white": "Weiß"}
NEAR_RATIO = 0.8  # ab 80 % des Limits: „fast erreicht“


def week_start(d):
    return d - timedelta(days=d.weekday())


def month_start(d):
    return d.replace(day=1)


def next_month(d):
    return (d.replace(day=28) + timedelta(days=4)).replace(day=1)


def prev_month(d):
    return (d.replace(day=1) - timedelta(days=1)).replace(day=1)


def period_range(kind, today, offset=0):
    """Halboffenes Intervall [start, end). offset 0 = aktuell, -1 = vorheriger Zyklus."""
    if kind == "day":
        s = today + timedelta(days=offset)
        return s, s + timedelta(days=1)
    if kind == "week":
        s = week_start(today) + timedelta(weeks=offset)
        return s, s + timedelta(days=7)
    s = month_start(today)
    for _ in range(abs(offset)):
        s = prev_month(s) if offset < 0 else next_month(s)
    return s, next_month(s)


def pct_change(cur, prev):
    if not prev:
        return None
    return round((cur - prev) / prev * 100, 1)


def spend_summary(items, start, end):
    sel = [i for i in items if start <= i.purchased_on < end]
    total = sum(i.total_cents for i in sel)
    grams = sum(i.grams for i in sel)
    return {"total": total, "grams": grams, "count": len(sel),
            "avg_kg": round(total * 1000 / grams) if grams else 0}


def inventory_stats(items, today):
    out = {}
    for kind in ("week", "month"):
        cur = spend_summary(items, *period_range(kind, today, 0))
        prev = spend_summary(items, *period_range(kind, today, -1))
        out[kind] = {"cur": cur, "prev": prev,
                     "delta_total": pct_change(cur["total"], prev["total"]),
                     "delta_avg": pct_change(cur["avg_kg"], prev["avg_kg"])}
    return out


def stock_by_kind(items, entries=()):
    """Bestand je Typ = Einkäufe minus in Cashflow-Einträgen erfasste Mengen."""
    out = {k: {"bought": 0, "sold": 0, "stock": 0, "total": 0} for k in KINDS}
    for i in items:
        if i.kind in out:
            out[i.kind]["bought"] += i.grams
            out[i.kind]["total"] += i.total_cents
    for e in entries:
        if getattr(e, "kind", None) in out and getattr(e, "grams", None):
            out[e.kind]["sold"] += e.grams
    for v in out.values():
        v["stock"] = v["bought"] - v["sold"]
    return out


def cash_summary(entries, start, end):
    sel = [e for e in entries if start <= e.occurred_on < end]
    total = sum(e.amount_cents for e in sel)
    people = len({e.contact_id for e in sel})
    return {"total": total, "count": len(sel), "people": people,
            "per_person": round(total / people) if people else 0}


def cash_stats(entries, today):
    out = {}
    for kind in ("day", "week", "month"):
        cur = cash_summary(entries, *period_range(kind, today, 0))
        prev = cash_summary(entries, *period_range(kind, today, -1))
        out[kind] = {"cur": cur, "prev": prev, "delta": pct_change(cur["total"], prev["total"])}
    return out


def top_contacts(entries, start, end, limit=10):
    sums = defaultdict(int)
    for e in entries:
        if start <= e.occurred_on < end:
            sums[e.contact_id] += e.amount_cents
    return sorted(sums.items(), key=lambda kv: (-kv[1], kv[0]))[:limit]


def monthly_series(entries, items, today, months=12):
    starts, s = [], month_start(today)
    for _ in range(months):
        starts.append(s)
        s = prev_month(s)
    starts.reverse()
    rows = []
    for s in starts:
        e = next_month(s)
        rev = sum(x.amount_cents for x in entries if s <= x.occurred_on < e)
        exp = sum(x.total_cents for x in items if s <= x.purchased_on < e)
        rows.append({"month": s, "revenue": rev, "expenses": exp, "profit": rev - exp})
    return rows


def _anomalies(rows, key, label):
    out = []
    if len(rows) < 3:
        return out
    for idx, r in enumerate(rows):
        others = [x[key] for j, x in enumerate(rows) if j != idx]
        mean = sum(others) / len(others)
        if mean <= 0:
            continue
        dev = (r[key] - mean) / mean
        if abs(dev) >= 0.5:
            out.append(f"{label} im {r['month'].strftime('%m/%Y')}: {dev * 100:+.0f} % gegenüber dem Durchschnitt der übrigen Monate.")
    return out


def analysis(entries, items, today, months=12):
    series = monthly_series(entries, items, today, months)
    cur = series[-1]
    last = [r for r in series[:-1] if r["revenue"] or r["expenses"]][-6:]
    n = len(last)
    avg = {k: (round(sum(r[k] for r in last) / n) if n else 0) for k in ("revenue", "expenses", "profit")}
    day = today.day
    days_in = (next_month(month_start(today)) - month_start(today)).days
    rev_proj = round(cur["revenue"] / day * days_in)
    exp_proj = max(cur["expenses"], avg["expenses"])
    forecast = {"revenue": rev_proj, "expenses": exp_proj, "profit": rev_proj - exp_proj}
    notes = _anomalies(last, "revenue", "Umsatz") + _anomalies(last, "expenses", "Ausgaben")
    weekday = defaultdict(int)
    for e in entries:
        weekday[e.occurred_on.weekday()] += e.amount_cents
    best = max(weekday.items(), key=lambda kv: kv[1])[0] if weekday else None
    rev_sum = sum(r["revenue"] for r in last)
    margin = round(sum(r["profit"] for r in last) / rev_sum * 100, 1) if n and rev_sum else None
    return {"series": series, "current": cur, "avg": avg, "forecast": forecast, "notes": notes,
            "best_weekday": best, "margin": margin, "months_used": n}


def limit_level(exposure_cents, limit_cents):
    """ok | near (>= 80 % des Limits) | exceeded (> Limit). Limit 0 = deaktiviert."""
    if not limit_cents or limit_cents <= 0:
        return "ok"
    if exposure_cents > limit_cents:
        return "exceeded"
    if exposure_cents >= limit_cents * NEAR_RATIO:
        return "near"
    return "ok"


def is_locked(lock_permanent, lock_until, today):
    return bool(lock_permanent) or bool(lock_until and lock_until >= today)
