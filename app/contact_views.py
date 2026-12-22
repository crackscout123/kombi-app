"""Kontakt-Statistik-Seite (Phase 2): GET /contacts/<id>.

Die Rechenlogik steckt in contact_stats.py (rein); hier nur Laden der Daten und Zeitraumfilter.
Parameter: ?gran=week|month (Auswertung je Woche/Monat), ?zeitraum=all|30|90|month|year.
"""
from datetime import date, timedelta

from flask import Blueprint, g, render_template, request
from sqlalchemy import select

from . import contact_loans as cl, contact_stats as cs, paycash, services as svc
from .db import Session
from .main import own_contact
from .models import CashEntry, Entry
from .security import login_required
from .util import today_berlin

bp = Blueprint("cstats", __name__)
ZEITRAEUME = {"all": "Gesamt", "30": "Letzte 30 Tage", "90": "Letzte 90 Tage", "month": "Dieser Monat", "year": "Dieses Jahr"}
GRANS = {"week": "Woche", "month": "Monat"}


def resolve_range(key, today):
    """Gibt (start, end) als halboffenes Intervall [start, end) zurueck; (None, None) = alles."""
    tomorrow = today + timedelta(days=1)
    if key in ("30", "90"):
        return today - timedelta(days=int(key) - 1), tomorrow
    if key == "month":
        return today.replace(day=1), tomorrow
    if key == "year":
        return date(today.year, 1, 1), tomorrow
    return None, None


@bp.get("/contacts/<int:cid>")
@login_required
def detail(cid):
    c = own_contact(cid)
    today = today_berlin()
    gran = request.args.get("gran") if request.args.get("gran") in GRANS else "month"
    zeit = request.args.get("zeitraum") if request.args.get("zeitraum") in ZEITRAEUME else "all"
    start, end = resolve_range(zeit, today)
    entries = Session.scalars(select(Entry).where(Entry.user_id == g.user.id, Entry.contact_id == c.id)).all()
    rows = [(e, svc.evaluate(e, today)) for e in entries
            if (start is None or e.loan_date >= start) and (end is None or e.loan_date < end)]
    cash = Session.scalars(select(CashEntry).where(CashEntry.user_id == g.user.id, CashEntry.contact_id == c.id)).all()
    repayment_ids = set(paycash.source_map([x.id for x in cash]))
    summary = cs.contact_summary(cash, rows, repayment_ids, today, gran, start, end)
    return render_template("contact_detail.html", c=c, s=summary, gran=gran, zeit=zeit, GRANS=GRANS,
                           ZEITRAEUME=ZEITRAEUME, start=start, end=end,
                           loans=cl.loan_list(rows, today), series=cl.series(cash, rows, gran, today, start, end))
