"""Kontakt-Statistik (Phase 2-5): GET /contacts/<id> und GET /contacts/stats (Vergleich).

Die Rechenlogik steckt in contact_stats.py (rein); hier nur Laden der Daten und Zeitraumfilter.
Parameter: ?gran=week|month (Auswertung je Woche/Monat), ?zeitraum=all|30|90|month|year.
"""
from datetime import date, timedelta
from types import SimpleNamespace as NS

from flask import Blueprint, g, render_template, request
from sqlalchemy import select

from . import contact_compare as cc, contact_extras as ce, contact_loans as cl, contact_stats as cs, paycash, services as svc
from .db import Session
from .inventory import StockItem, StockLink
from .loanstock import EntryStockLink
from .main import own_contact
from .models import CashEntry, Contact, Entry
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


def _raffle_records_by_contact(contacts):
    """Verlosungen je Kontakt {contact_id: [records]}. Gewinner ueber das Los, ohne Los (geloescht) ueber den Namen."""
    ids = [c.id for c in contacts]
    if not ids:
        return {}
    tickets = Session.scalars(select(RaffleTicket).where(RaffleTicket.user_id == g.user.id,
                                                         RaffleTicket.contact_id.in_(ids))).all()
    winners = Session.scalars(select(RaffleWinner).where(RaffleWinner.user_id == g.user.id)).all()
    raffles = {r.id: r for r in Session.scalars(select(Raffle).where(Raffle.user_id == g.user.id))}
    out = {}
    for c in contacts:
        mine = [t for t in tickets if t.contact_id == c.id]
        tids = {t.id for t in mine}
        won = [w for w in winners if w.ticket_id in tids or (w.ticket_id is None and w.winner_name == c.display)]
        rids = {t.raffle_id for t in mine} | {w.raffle_id for w in won}
        out[c.id] = [NS(raffle_id=rid, name=raffles[rid].name, on=(raffles[rid].drawn_at or raffles[rid].created_at).date(),
                        drawn=bool(raffles[rid].drawn_at), tickets=sum(1 for t in mine if t.raffle_id == rid),
                        wins=[w.prize_title or "" for w in won if w.raffle_id == rid])
                     for rid in rids if rid in raffles]
    return out


@bp.get("/contacts/<int:cid>")
@login_required
def detail(cid):
    c = own_contact(cid)
    today = today_berlin()
    gran = request.args.get("gran") if request.args.get("gran") in GRANS else "month"
    zeit = request.args.get("zeitraum") if request.args.get("zeitraum") in ZEITRAEUME else "all"
    start, end = resolve_range(zeit, today)
    entries = Session.scalars(select(Entry).where(Entry.user_id == g.user.id, Entry.contact_id == c.id)).all()
    all_rows = [(e, svc.evaluate(e, today)) for e in entries]
    rows = [(e, svc.evaluate(e, today)) for e in entries
            if (start is None or e.loan_date >= start) and (end is None or e.loan_date < end)]
    cash = Session.scalars(select(CashEntry).where(CashEntry.user_id == g.user.id, CashEntry.contact_id == c.id)).all()
    cash_entries = sorted(cash, key=lambda x: (x.occurred_on, x.id), reverse=True)
    repayment_ids = set(paycash.source_map([x.id for x in cash]))
    raffle_records = _raffle_records_by_contact([c]).get(c.id, [])
    summary = cs.contact_summary(cash, rows, repayment_ids, today, gran, start, end)
    return render_template("contact_detail.html", c=c, s=summary, gran=gran, zeit=zeit, GRANS=GRANS,
                           ZEITRAEUME=ZEITRAEUME, start=start, end=end,
                           loans=cl.loan_list(rows, today), series=cl.series(cash, rows, gran, today, start, end),
                           all_loans=cl.loan_list(all_rows, today),
                           cash_entries=cash_entries, from_payment=paycash.source_map([x.id for x in cash]),
                           stock=ce.stock_stats(_stock_records(cash, [e for e, _ in rows]), start, end),
                           raffles=ce.raffle_stats(raffle_records, start, end),
                           all_raffles=ce.raffle_stats(raffle_records, None, None))


@bp.get("/contacts/stats")
@login_required
def compare():
    today = today_berlin()
    zeit = request.args.get("zeitraum") if request.args.get("zeitraum") in ZEITRAEUME else "all"
    sort = request.args.get("sort") if request.args.get("sort") in cc.SORT_KEYS else "income"
    direction = request.args.get("dir") if request.args.get("dir") in ("asc", "desc") else ("asc" if sort == "name" else "desc")
    start, end = resolve_range(zeit, today)
    contacts = Session.scalars(select(Contact).where(Contact.user_id == g.user.id)).all()
    entries = Session.scalars(select(Entry).where(Entry.user_id == g.user.id)).all()
    cash = Session.scalars(select(CashEntry).where(CashEntry.user_id == g.user.id,
                                                   CashEntry.contact_id.is_not(None))).all()
    repayment_ids = set(paycash.source_map([x.id for x in cash]))
    loans_by, cash_by = {}, {}
    for e in entries:
        if (start is None or e.loan_date >= start) and (end is None or e.loan_date < end):
            loans_by.setdefault(e.contact_id, []).append((e, svc.evaluate(e, today)))
    for x in cash:
        cash_by.setdefault(x.contact_id, []).append(x)
    raffles = _raffle_records_by_contact(contacts)
    rows = []
    for c in contacts:
        s = cs.contact_summary(cash_by.get(c.id, []), loans_by.get(c.id, []), repayment_ids, today, "month", start, end)
        rows.append(cc.build_row(c.id, c.display, s, ce.raffle_stats(raffles.get(c.id, []), start, end)))
    rows = cc.sort_rows(rows, sort, direction == "desc")
    return render_template("contact_compare.html", rows=rows, tot=cc.totals(rows), sort=sort, direction=direction,
                           zeit=zeit, ZEITRAEUME=ZEITRAEUME)
