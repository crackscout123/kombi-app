"""Vergleichstabelle ueber alle Kontakte (Phase 5). Rein, ohne DB-Zugriff."""

SORT_KEYS = ("name", "income", "sales", "lent", "taken", "loans", "ratio", "avg_days", "fee_earned", "fee_accrued",
             "raffles", "won", "lost", "win_rate")
SUM_KEYS = ("income", "sales", "lent", "taken", "loans", "fee_earned", "fee_accrued", "raffles", "won", "lost")


def avg_close_days(loan_stats):
    """Gewichteter Durchschnitt der Dauer bis Schliessung ueber beide Richtungen (None ohne geschlossene Leihe)."""
    n = tot = 0
    for d in ("give", "take"):
        dur = loan_stats[d]["duration"]
        if dur["closed"]:
            n += dur["closed"]
            tot += dur["avg_days"] * dur["closed"]
    return round(tot / n, 1) if n else None


def build_row(contact_id, name, summary, raffle):
    """Eine Tabellenzeile. summary: contact_stats.contact_summary, raffle: contact_extras.raffle_stats."""
    ls = summary["loans"]
    return {"id": contact_id, "name": name, "income": summary["total_income"], "sales": summary["sales"],
            "lent": summary["total_lent"], "taken": ls["take"]["principal"], "loans": summary["loans_total"],
            "ratio": summary["ratio"]["ratio"], "avg_days": avg_close_days(ls),
            "fee_earned": summary["fee_earned"], "fee_accrued": summary["fee_accrued"],
            "raffles": raffle["participated"], "won": raffle["won"], "lost": raffle["lost"],
            "win_rate": raffle["win_rate"]}


def sort_rows(rows, key="income", desc=True):
    """Sortiert nach Spalte. Leere Werte (None) stehen immer am Ende; Gleichstand nach Name."""
    if key not in SORT_KEYS:
        key = "income"
    filled = [r for r in rows if r[key] is not None]
    empty = [r for r in rows if r[key] is None]
    filled.sort(key=lambda r: r["name"].lower())
    if key == "name":
        filled.sort(key=lambda r: r["name"].lower(), reverse=desc)
    else:
        filled.sort(key=lambda r: r[key], reverse=desc)
    empty.sort(key=lambda r: r["name"].lower())
    return filled + empty


def totals(rows):
    return {k: sum(r[k] for r in rows) for k in SUM_KEYS}
