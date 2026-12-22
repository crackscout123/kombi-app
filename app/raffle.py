'''Verlosungen: mehrere Verlosungen mit Lostopf (automatisch aus Cashflow-Einnahmen oder manuell), Auslosung
und Gewinnen aus dem Inventar.

Einbindung: app/__init__.py (raffle.ensure_schema, raffle.bp), app/v2.py (apply_to_entry / remove_for_entry).
Live-Vorschau im Cashflow-Formular: GET /raffles/eligible (static/raffle.js).
Lose entstehen nur aus Cashflow-Einnahmen (dort gibt es Betrag und Menge in g), nicht aus Leihen.
'''
import secrets
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from flask import Blueprint, abort, flash, g, jsonify, redirect, render_template, request, url_for
from sqlalchemy import Boolean, Date, DateTime, ForeignKey, Integer, Numeric, String, event, func, or_, select
from sqlalchemy.orm import Mapped, mapped_column, relationship

from . import audit
from .db import Base, Session
from .inventory import StockItem, StockMovement, items_for
from .models import CashEntry, Contact  # noqa: F401  (Tabellen cash_entries/contacts fuer ForeignKeys)
from .security import login_required
from .util import fmt_quantity, parse_date, parse_eur, parse_int, parse_quantity, today_berlin, utcnow

bp = Blueprint('raffle', __name__, url_prefix='/raffles')
SCOPES = {'contact': 'pro Kontakt (gesamt)', 'purchase': 'pro Kauf', 'contact_day': 'pro Kontakt und Tag',
          'day': 'pro Tag (alle Kontakte)'}
MODES = {'auto': 'Automatisch eintragen (nur Info beim Eintragen)',
         'ask': 'Beim Eintragen abfragen (vorausgewählte Checkbox)'}
MAX_WINNERS = 20


class Raffle(Base):
    __tablename__ = 'raffles'
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id'), index=True)
    name: Mapped[str] = mapped_column(String(120))
    description: Mapped[str | None] = mapped_column(String(500))
    combinable: Mapped[bool] = mapped_column(Boolean, default=True)
    min_eur_per_g: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal('0'))
    permanent: Mapped[bool] = mapped_column(Boolean, default=False)
    start_date: Mapped[date | None] = mapped_column(Date)
    end_date: Mapped[date | None] = mapped_column(Date)
    max_tickets: Mapped[int | None] = mapped_column(Integer)
    max_scope: Mapped[str] = mapped_column(String(16), default='purchase')
    mode: Mapped[str] = mapped_column(String(8), default='ask')
    winner_count: Mapped[int] = mapped_column(Integer, default=1)
    drawn_at: Mapped[datetime | None] = mapped_column(DateTime)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    prizes = relationship('RafflePrize', cascade='all, delete-orphan', order_by='RafflePrize.place')
    tickets = relationship('RaffleTicket', cascade='all, delete-orphan', order_by='RaffleTicket.id')
    winners = relationship('RaffleWinner', cascade='all, delete-orphan', order_by='RaffleWinner.place')


class RafflePrize(Base):
    __tablename__ = 'raffle_prizes'
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id'), index=True)
    raffle_id: Mapped[int] = mapped_column(ForeignKey('raffles.id', ondelete='CASCADE'), index=True)
    place: Mapped[int] = mapped_column(Integer)
    title: Mapped[str | None] = mapped_column(String(120))
    stock_item_id: Mapped[int | None] = mapped_column(ForeignKey('stock_items.id', ondelete='SET NULL'))
    quantity: Mapped[Decimal | None] = mapped_column(Numeric(14, 3))
    booked: Mapped[bool] = mapped_column(Boolean, default=False)
    item = relationship(StockItem)


class RaffleTicket(Base):
    __tablename__ = 'raffle_tickets'
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id'), index=True)
    raffle_id: Mapped[int] = mapped_column(ForeignKey('raffles.id', ondelete='CASCADE'), index=True)
    contact_id: Mapped[int | None] = mapped_column(ForeignKey('contacts.id', ondelete='SET NULL'))
    label: Mapped[str | None] = mapped_column(String(120))
    cash_entry_id: Mapped[int | None] = mapped_column(ForeignKey('cash_entries.id', ondelete='SET NULL'), index=True)
    source: Mapped[str] = mapped_column(String(8), default='auto')
    on_date: Mapped[date] = mapped_column(Date)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    contact = relationship(Contact)


class RaffleWinner(Base):
    __tablename__ = 'raffle_winners'
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id'), index=True)
    raffle_id: Mapped[int] = mapped_column(ForeignKey('raffles.id', ondelete='CASCADE'), index=True)
    place: Mapped[int] = mapped_column(Integer)
    ticket_id: Mapped[int | None] = mapped_column(ForeignKey('raffle_tickets.id', ondelete='SET NULL'))
    winner_name: Mapped[str] = mapped_column(String(160))
    prize_title: Mapped[str | None] = mapped_column(String(120))


def ensure_schema(engine):
    Base.metadata.create_all(engine, tables=[Raffle.__table__, RafflePrize.__table__, RaffleTicket.__table__,
                                             RaffleWinner.__table__])


# ---------------------------------------------------------------- Regeln (rein, testbar)
def why_not(r, direction, amount_cents, pieces, on, contact_id):
    '''Gibt den Grund zurueck, warum ein Cashflow-Eintrag nicht in die Verlosung passt (None = passt).'''
    if r.drawn_at:
        return 'bereits ausgelost'
    if direction != 'in':
        return 'nur Einnahmen'
    if not r.permanent:
        if r.start_date and on < r.start_date:
            return 'noch nicht gestartet'
        if r.end_date and on > r.end_date:
            return 'beendet'
    th = Decimal(r.min_eur_per_g or 0)
    if th > 0:
        if not pieces or pieces <= 0:
            return 'Menge fehlt'
        if Decimal(amount_cents) < th * 100 * Decimal(pieces):
            return 'unter Mindestpreis'
    if r.max_scope in ('contact', 'contact_day') and not contact_id:
        return 'Kontakt fehlt'
    return None


def remaining(r, contact_id, on, ignore_entry=None):
    '''Noch erlaubte Lose (None = unbegrenzt).'''
    if r.max_tickets is None:
        return None
    if r.max_scope == 'purchase':
        return r.max_tickets
    q = select(func.count(RaffleTicket.id)).where(RaffleTicket.raffle_id == r.id)
    if ignore_entry:
        q = q.where(or_(RaffleTicket.cash_entry_id.is_(None), RaffleTicket.cash_entry_id != ignore_entry))
    if r.max_scope in ('contact', 'contact_day'):
        q = q.where(RaffleTicket.contact_id == contact_id)
    if r.max_scope in ('contact_day', 'day'):
        q = q.where(RaffleTicket.on_date == on)
    return max(0, r.max_tickets - (Session.scalar(q) or 0))


def eligible(uid, direction, amount_cents, pieces, on, contact_id, ignore_entry=None):
    out = []
    rows = Session.scalars(select(Raffle).where(Raffle.user_id == uid, Raffle.drawn_at.is_(None))
                           .order_by(Raffle.id)).all()
    for r in rows:
        if why_not(r, direction, amount_cents, pieces, on, contact_id):
            continue
        rem = remaining(r, contact_id, on, ignore_entry)
        if rem == 0:
            continue
        out.append({'raffle': r, 'remaining': rem})
    return out


# ---------------------------------------------------------------- Cashflow-Anbindung
def remove_for_entry(entry_id, detach=False):
    '''Entfernt die Lose eines Cashflow-Eintrags aus offenen Verlosungen (ausgloste bleiben unveraendert).'''
    rows = Session.scalars(select(RaffleTicket).join(Raffle, Raffle.id == RaffleTicket.raffle_id)
                           .where(RaffleTicket.cash_entry_id == entry_id, Raffle.drawn_at.is_(None))).all()
    for t in rows:
        Session.delete(t)
    Session.flush()
    if detach:
        for t in Session.scalars(select(RaffleTicket).where(RaffleTicket.cash_entry_id == entry_id)).all():
            t.cash_entry_id = None
        Session.flush()


def apply_to_entry(entry, form):
    '''Traegt einen gespeicherten Cashflow-Eintrag in passende Verlosungen ein. Gibt [(Text, Kategorie)] zurueck.'''
    remove_for_entry(entry.id)
    elig = eligible(entry.user_id, entry.direction, entry.amount_cents, entry.pieces, entry.occurred_on,
                    entry.contact_id)
    panel = form.get('raffle_panel') == '1'
    chosen = set(form.getlist('raffle_ids', type=int))
    picked = [e for e in elig if e['raffle'].mode == 'auto' or not panel or e['raffle'].id in chosen]
    msgs = []
    excl = [e for e in picked if not e['raffle'].combinable]
    if excl and len(picked) > 1:
        skipped = ', '.join(e['raffle'].name for e in picked if e is not excl[0])
        picked = [excl[0]]
        msgs.append((f'Verlosung {excl[0]["raffle"].name} ist nicht kombinierbar, übersprungen: {skipped}.', 'warn'))
    for e in picked:
        r, rem = e['raffle'], e['remaining']
        n = form.get(f'tickets_{r.id}', type=int, default=1)
        n = max(1, min(n, rem if rem is not None else 100))
        for _ in range(n):
            Session.add(RaffleTicket(user_id=entry.user_id, raffle_id=r.id, contact_id=entry.contact_id,
                                     cash_entry_id=entry.id, source='auto', on_date=entry.occurred_on))
        how = ' (automatisch)' if r.mode == 'auto' else ''
        msgs.append((f'Verlosung {r.name}: {n} {"Los" if n == 1 else "Lose"} eingetragen{how}.', 'ok'))
    return msgs


# ---------------------------------------------------------------- Hilfen
def _own(rid):
    r = Session.get(Raffle, rid)
    if not r or r.user_id != g.user.id:
        abort(404)
    return r


def _contacts():
    return Session.scalars(select(Contact).where(Contact.user_id == g.user.id).order_by(Contact.first_name)).all()


def _ctx():
    return dict(SCOPES=SCOPES, MODES=MODES, stock_items=items_for(g.user.id))


def state_of(r):
    if r.drawn_at:
        return 'ausgelost'
    if r.permanent:
        return 'läuft (permanent)'
    t = today_berlin()
    if r.start_date and t < r.start_date:
        return 'geplant'
    if r.end_date and t > r.end_date:
        return 'beendet, nicht ausgelost'
    return 'läuft'


def _name(t):
    return t.contact.display if t.contact else (t.label or '?')


def _ident(t):
    if t.contact_id:
        return ('c', t.contact_id)
    if t.label:
        return ('l', t.label.strip().lower())
    return ('t', t.id)


def _dec2(raw, label):
    try:
        v = Decimal((raw or '0').strip().replace(',', '.') or '0').quantize(Decimal('0.01'))
    except InvalidOperation:
        raise ValueError(f'{label}: ungültige Zahl.')
    if v < 0 or v > Decimal('100000'):
        raise ValueError(f'{label}: Wert außerhalb des erlaubten Bereichs.')
    return v


def _parse(form):
    errors, d, prizes = [], {}, []
    d['name'] = (form.get('name') or '').strip()[:120]
    if not d['name']:
        errors.append('Name fehlt.')
    d['description'] = (form.get('description') or '').strip()[:500] or None
    d['combinable'] = form.get('combinable', '1') != '0'
    try:
        d['min_eur_per_g'] = _dec2(form.get('min_eur_per_g'), 'Mindestpreis €/g')
    except ValueError as exc:
        errors.append(str(exc))
        d['min_eur_per_g'] = Decimal('0')
    d['permanent'] = bool(form.get('permanent'))
    d['start_date'] = d['end_date'] = None
    if not d['permanent']:
        try:
            d['start_date'] = parse_date(form.get('start_date'))
            d['end_date'] = parse_date(form.get('end_date'))
            if d['end_date'] < d['start_date']:
                errors.append('Das Ende darf nicht vor dem Start liegen.')
        except ValueError:
            errors.append('Start- und Enddatum angeben oder „Dauerhaft“ wählen.')
    raw = (form.get('max_tickets') or '').strip()
    d['max_tickets'] = None
    if raw:
        try:
            d['max_tickets'] = parse_int(raw, 1, 1000, 'Max. Lose')
        except ValueError as exc:
            errors.append(str(exc))
    d['max_scope'] = form.get('max_scope') if form.get('max_scope') in SCOPES else 'purchase'
    d['mode'] = form.get('mode') if form.get('mode') in MODES else 'ask'
    try:
        d['winner_count'] = parse_int(form.get('winner_count') or '1', 1, MAX_WINNERS, 'Gewinner')
    except ValueError as exc:
        errors.append(str(exc))
        d['winner_count'] = 1
    for i in range(1, d['winner_count'] + 1):
        title = (form.get(f'prize_title_{i}') or '').strip()[:120]
        sid, q = form.get(f'prize_item_{i}', type=int), None
        if sid:
            it = Session.get(StockItem, sid)
            if not it or it.user_id != g.user.id:
                errors.append(f'Platz {i}: ungültiger Artikel.')
                continue
            try:
                q = parse_quantity(form.get(f'prize_qty_{i}'), label=f'Platz {i}: Menge')
            except ValueError as exc:
                errors.append(str(exc))
                continue
            title = title or it.name
        prizes.append(dict(place=i, title=title or None, stock_item_id=sid or None, quantity=q))
    return d, prizes, errors


def _set_prizes(r, prizes):
    r.prizes.clear()
    Session.flush()
    for p in prizes:
        r.prizes.append(RafflePrize(user_id=r.user_id, **p))


def _form_from(r):
    f = {'name': r.name, 'description': r.description or '', 'combinable': '1' if r.combinable else '0',
         'min_eur_per_g': format(Decimal(r.min_eur_per_g).normalize(), 'f').replace('.', ','),
         'permanent': '1' if r.permanent else '', 'start_date': r.start_date.isoformat() if r.start_date else '',
         'end_date': r.end_date.isoformat() if r.end_date else '',
         'max_tickets': str(r.max_tickets) if r.max_tickets else '', 'max_scope': r.max_scope, 'mode': r.mode,
         'winner_count': str(r.winner_count)}
    for p in r.prizes:
        f[f'prize_title_{p.place}'] = p.title or ''
        f[f'prize_item_{p.place}'] = p.stock_item_id or ''
        f[f'prize_qty_{p.place}'] = fmt_quantity(p.quantity) if p.quantity is not None else ''
    return f


# ---------------------------------------------------------------- Seiten
@bp.get('/')
@login_required
def index():
    rows = Session.scalars(select(Raffle).where(Raffle.user_id == g.user.id)
                           .order_by(Raffle.drawn_at.isnot(None), Raffle.id.desc())).all()
    counts = dict(Session.execute(select(RaffleTicket.raffle_id, func.count(RaffleTicket.id))
                                  .where(RaffleTicket.user_id == g.user.id).group_by(RaffleTicket.raffle_id)).all())
    return render_template('raffles.html', rows=rows, counts=counts, state=state_of)


@bp.route('/new', methods=['GET', 'POST'])
@login_required
def new():
    if request.method == 'POST':
        d, prizes, errors = _parse(request.form)
        if errors:
            for m in errors:
                flash(m, 'error')
            return render_template('raffle_form.html', f=request.form, edit=False, **_ctx()), 400
        r = Raffle(user_id=g.user.id, **d)
        Session.add(r)
        Session.flush()
        _set_prizes(r, prizes)
        Session.commit()
        flash('Verlosung angelegt.', 'ok')
        return redirect(url_for('raffle.detail', rid=r.id))
    f = {'combinable': '1', 'min_eur_per_g': '0', 'max_scope': 'purchase', 'mode': 'ask', 'winner_count': '1'}
    return render_template('raffle_form.html', f=f, edit=False, **_ctx())


@bp.get('/<int:rid>')
@login_required
def detail(rid):
    r = _own(rid)
    summary = {}
    for t in r.tickets:
        summary[_name(t)] = summary.get(_name(t), 0) + 1
    return render_template('raffle_detail.html', r=r, state=state_of(r), contacts=_contacts(), name=_name,
                           summary=sorted(summary.items(), key=lambda kv: (-kv[1], kv[0].lower())), SCOPES=SCOPES,
                           MODES=MODES)


@bp.route('/<int:rid>/edit', methods=['GET', 'POST'])
@login_required
def edit(rid):
    r = _own(rid)
    if r.drawn_at:
        flash('Eine ausgloste Verlosung kann nicht mehr bearbeitet werden.', 'error')
        return redirect(url_for('raffle.detail', rid=rid))
    if request.method == 'POST':
        d, prizes, errors = _parse(request.form)
        if errors:
            for m in errors:
                flash(m, 'error')
            return render_template('raffle_form.html', f=request.form, edit=True, r=r, **_ctx()), 400
        for k, v in d.items():
            setattr(r, k, v)
        _set_prizes(r, prizes)
        Session.commit()
        flash('Gespeichert.', 'ok')
        return redirect(url_for('raffle.detail', rid=rid))
    return render_template('raffle_form.html', f=_form_from(r), edit=True, r=r, **_ctx())


@bp.post('/<int:rid>/delete')
@login_required
def delete(rid):
    Session.delete(_own(rid))
    Session.commit()
    flash('Verlosung gelöscht.', 'ok')
    return redirect(url_for('raffle.index'))


@bp.post('/<int:rid>/tickets')
@login_required
def ticket_add(rid):
    r = _own(rid)
    back = redirect(url_for('raffle.detail', rid=rid))
    if r.drawn_at:
        flash('Die Verlosung ist bereits ausgelost.', 'error')
        return back
    cid = request.form.get('contact_id', type=int)
    label = (request.form.get('label') or '').strip()[:120] or None
    if cid:
        c = Session.get(Contact, cid)
        if not c or c.user_id != g.user.id:
            flash('Ungültiger Kontakt.', 'error')
            return back
        label = None
    elif not label:
        flash('Bitte einen Kontakt wählen oder einen Namen eingeben.', 'error')
        return back
    try:
        n = parse_int(request.form.get('count') or '1', 1, 1000, 'Anzahl')
    except ValueError as exc:
        flash(str(exc), 'error')
        return back
    for _ in range(n):
        Session.add(RaffleTicket(user_id=g.user.id, raffle_id=r.id, contact_id=cid or None, label=label,
                                 source='manual', on_date=today_berlin()))
    Session.commit()
    flash(f'{n} {"Los" if n == 1 else "Lose"} hinzugefügt.', 'ok')
    return back


@bp.post('/<int:rid>/tickets/<int:tid>/delete')
@login_required
def ticket_delete(rid, tid):
    r = _own(rid)
    t = Session.get(RaffleTicket, tid)
    if r.drawn_at or not t or t.raffle_id != r.id:
        abort(404)
    Session.delete(t)
    Session.commit()
    flash('Los entfernt.', 'ok')
    return redirect(url_for('raffle.detail', rid=rid))


@bp.post('/<int:rid>/draw')
@login_required
def draw(rid):
    r = _own(rid)
    back = redirect(url_for('raffle.detail', rid=rid))
    if r.drawn_at:
        flash('Diese Verlosung wurde bereits ausgelost.', 'error')
        return back
    if not request.form.get('confirm'):
        flash('Bitte die Auslosung bestätigen.', 'error')
        return back
    groups = {}
    for t in r.tickets:
        groups.setdefault(_ident(t), []).append(t)
    n = min(r.winner_count, len(groups))
    if n == 0:
        flash('Der Lostopf ist leer.', 'error')
        return back
    prizes = {p.place: p for p in r.prizes}
    need = {}
    for place in range(1, n + 1):
        p = prizes.get(place)
        if p and p.stock_item_id and p.quantity:
            need[p.stock_item_id] = need.get(p.stock_item_id, Decimal('0')) + p.quantity
    warns = []
    for sid, q in need.items():
        it = Session.get(StockItem, sid)
        if it and it.quantity < q:
            msg = (f'Bestand von {it.name} reicht nicht: {fmt_quantity(it.quantity)} {it.unit} vorhanden, '
                   f'{fmt_quantity(q)} {it.unit} benötigt.')
            if it.block_on_shortage:
                flash(msg + ' Auslosung abgebrochen.', 'error')
                return back
            warns.append(msg)
    rng = secrets.SystemRandom()
    pool = list(r.tickets)
    for place in range(1, n + 1):
        t = rng.choice(pool)
        key = _ident(t)
        pool = [x for x in pool if _ident(x) != key]
        p = prizes.get(place)
        Session.add(RaffleWinner(user_id=r.user_id, raffle_id=r.id, place=place, ticket_id=t.id,
                                 winner_name=_name(t)[:160], prize_title=p.title if p else None))
        if p and p.stock_item_id and p.quantity:
            it = Session.get(StockItem, p.stock_item_id)
            it.quantity -= p.quantity
            Session.add(StockMovement(item_id=it.id, delta=-p.quantity,
                                      reason=f'Verlosung {r.name}, Platz {place}'[:200]))
            p.booked = True
    r.drawn_at = utcnow()
    Session.commit()
    for w in warns:
        flash(w, 'warn')
    if n < r.winner_count:
        flash(f'Nur {n} verschiedene Teilnehmer im Lostopf: {n} statt {r.winner_count} Gewinner gezogen.', 'warn')
    flash('Auslosung durchgeführt.', 'ok')
    return back


@bp.get('/eligible')
@login_required
def eligible_json():
    a = request.args
    try:
        amount = parse_eur(a.get('amount'))
    except ValueError:
        amount = 0
    pieces = None
    raw = (a.get('pieces') or '').strip().lower().rstrip('g').strip()
    if raw:
        try:
            pieces = parse_quantity(raw, lo=Decimal('0'))
        except ValueError:
            pieces = None
    try:
        on = parse_date(a.get('occurred_on'))
    except ValueError:
        on = today_berlin()
    cid = a.get('contact_id', type=int)
    if cid:
        c = Session.get(Contact, cid)
        cid = cid if c and c.user_id == g.user.id else None
    entry_id = a.get('entry_id', type=int)
    if entry_id:
        ce = Session.get(CashEntry, entry_id)
        entry_id = entry_id if ce and ce.user_id == g.user.id else None
    if amount <= 0:
        return jsonify(items=[])
    items = []
    for e in eligible(g.user.id, a.get('direction'), amount, pieces, on, cid, ignore_entry=entry_id):
        r = e['raffle']
        ex = 0
        if entry_id:
            ex = Session.scalar(select(func.count(RaffleTicket.id)).where(
                RaffleTicket.raffle_id == r.id, RaffleTicket.cash_entry_id == entry_id)) or 0
        items.append(dict(id=r.id, name=r.name, mode=r.mode, exclusive=not r.combinable,
                          remaining=e['remaining'], existing=ex, scope=SCOPES.get(r.max_scope, '')))
    return jsonify(items=items)


# Audit-Log: Verlosungs-Tabellen einhaengen (ohne audit.py zu aendern)
audit.TABLES.update({'raffles': 'Verlosung', 'raffle_prizes': 'Verlosungs-Gewinn',
                     'raffle_tickets': 'Verlosungs-Los', 'raffle_winners': 'Verlosungs-Gewinner'})
for _cls in (Raffle, RafflePrize, RaffleTicket, RaffleWinner):
    event.listen(_cls, 'after_insert', audit._on_insert)
    event.listen(_cls, 'after_update', audit._on_update)
    event.listen(_cls, 'after_delete', audit._on_delete)
