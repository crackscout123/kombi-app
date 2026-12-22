"""Kontakt-Statistik-Seite (Phase 2-4): GET /contacts/<id>.

Die Rechenlogik steckt in contact_stats.py (rein); hier nur Laden der Daten und Zeitraumfilter.
Parameter: ?gran=week|month (Auswertung je Woche/Monat), ?zeitraum=all|30|90|month|year.
"""
from datetime import date, timedelta
from types import SimpleNamespace as NS

from flask import Blueprint, g, render_template, request
from sqlalchemy import and_, or_, select

from . import contact_extras as ce, contact_loans as cl, contact_stats as cs, paycash, services as svc
from .db import Session
from .inventory import StockItem, StockLink
from .loanstock import EntryStockLink
from .main import own_contact
from .models import CashEntry, Entry
from .raffle import Raffle, RaffleTicket, RaffleWinner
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


def _stock_records(cash, entries):
    """Bestandsbewegungen des Kontakts: Verkaeufe/Wareneingang (Cashflow) und verliehene Mengen (Leihen)."""
    recs = []
    by_cash = {x.id: x for x in cash}
    if by_cash:
        q = (select(StockLink, StockItem).join(StockItem, StockItem.id == StockLink.item_id)
             .where(StockLink.cash_entry_id.in_(list(by_cash))))
        for link, item in Session.execute(q).all():
            x = by_cash[link.cash_entry_id]
            recs.append(NS(kind="sale" if x.direction == "in" else "purchase", item=item.name, unit=item.unit,
                           qty=abs(link.delta), on=x.occurred_on))
    by_entry = {e.id: e for e in entries}
    if by_entry:
        q = (select(EntryStockLink, StockItem).join(StockItem, StockItem.id == EntryStockLink.item_id)
             .where(EntryStockLink.entry_id.in_(list(by_entry))))
        for link, item in Session.execute(q).all():
            recs.append(NS(kind="loan", item=item.name, unit=item.unit, qty=abs(link.delta),
                           on=by_entry[link.entry_id].loan_date))
    return recs


def _raffle_records(c):
    """Verlosungen des Kontakts. Gewinner werden ueber das Los zugeordnet, ohne Los (geloescht) ueber den Namen."""
    tickets = Session.scalars(select(RaffleTicket).where(RaffleTicket.user_id == g.user.id,
                                                         RaffleTicket.contact_id == c.id)).all()
    tids = {t.id for t in tickets}
    conds = [and_(RaffleWinner.ticket_id.is_(None), RaffleWinner.winner_name == c.display)]
    if tids:
        conds.append(RaffleWinner.ticket_id.in_(tids))
    winners = Session.scalars(select(RaffleWinner).where(RaffleWinner.user_id == g.user.id, or_(*conds))).all()
    rids = {t.raffle_id for t in tickets} | {w.raffle_id for w in winners}
    if not rids:
        return []
    raffles = Session.scalars(select(Raffle).where(Raffle.user_id == g.user.id, Raffle.id.in_(rids))).all()
    recs = []
    for r in raffles:
        recs.append(NS(raffle_id=r.id, name=r.name, on=(r.drawn_at or r.created_at).date(), drawn=bool(r.drawn_at),
                       tickets=sum(1 for t in tickets if t.raffle_id == r.id),
                       wins=[w.prize_title or "" for w in winners if w.raffle_id == r.id]))
    return recs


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
                           loans=cl.loan_list(rows, today), series=cl.series(cash, rows, gran, today, start, end),
                           stock=ce.stock_stats(_stock_records(cash, [e for e, _ in rows]), start, end),
                           raffles=ce.raffle_stats(_raffle_records(c), start, end))
