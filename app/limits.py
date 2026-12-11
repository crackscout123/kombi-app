"""Max-Kombi-Limit und Kombi-Sperre (DB-nahe Hilfsfunktionen)."""
from flask import g
from sqlalchemy import select

from . import appsettings as S, services as svc, stats as st
from .db import Session
from .models import Contact
from .util import fmt_date, today_berlin


def max_kombi_cents():
    try:
        return max(0, int(S.get("max_kombi_cents") or 0))
    except (TypeError, ValueError):
        return 0


def exposure_by_contact(user_id):
    """Offene Forderungen (Saldo inkl. Aufpreis) je Kontakt; ausgeschlossene Einträge zählen nicht."""
    out = {}
    for e in svc.entries_for(user_id):
        if e.direction != "give" or e.exclude_from_total:
            continue
        out[e.contact_id] = out.get(e.contact_id, 0) + max(svc.evaluate(e).saldo, 0)
    return out


def lock_reason(contact, today=None):
    today = today or today_berlin()
    if contact.lock_permanent:
        return "dauerhaft gesperrt"
    if contact.lock_until and contact.lock_until >= today:
        return f"bis {fmt_date(contact.lock_until)} gesperrt"
    return None


def check_entry(user_id, d, existing=None):
    """Prüft einen geparsten Eintrag gegen das Limit. Gibt (level, offen_danach, limit) zurück."""
    limit = max_kombi_cents()
    if not limit or d.get("direction") != "give" or d.get("exclude_from_total"):
        return "ok", 0, limit
    expo = exposure_by_contact(user_id).get(d["contact_id"], 0)
    if (existing is not None and existing.direction == "give" and not existing.exclude_from_total
            and existing.contact_id == d["contact_id"]):
        expo -= max(svc.evaluate(existing).saldo, 0)  # bisheriger Stand des bearbeiteten Eintrags entfällt
    after = expo + d["principal_cents"]
    return st.limit_level(after, limit), after, limit


def contact_flags():
    """Pro Request gecachte Map contact_id -> {level, exposure, locked} für Templates."""
    cached = getattr(g, "_contact_flags", None)
    if cached is not None:
        return cached
    out = {}
    user = g.get("user")
    if user is not None:
        limit = max_kombi_cents()
        expo = exposure_by_contact(user.id) if limit else {}
        today = today_berlin()
        for c in Session.scalars(select(Contact).where(Contact.user_id == user.id)):
            out[c.id] = {"level": st.limit_level(expo.get(c.id, 0), limit), "exposure": expo.get(c.id, 0),
                         "locked": st.is_locked(c.lock_permanent, c.lock_until, today)}
    g._contact_flags = out
    return out
