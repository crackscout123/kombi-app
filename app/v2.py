import calendar
from datetime import timedelta
from decimal import Decimal

from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for
from sqlalchemy import select

from . import appsettings as S
from . import inventory, paycash, raffle
from . import services as svc
from .db import Session
from .models import CashEntry, Contact
from .security import admin_required, login_required
from .util import fmt_eur, fmt_quantity, parse_date, parse_eur, parse_int, parse_quantity, today_berlin, fmt_date
from .alerts import match_entry

bp = Blueprint("v2", __name__)
DIRS = {"in": "Einnahme", "out": "Ausgabe"}
ZEIT = {"tag": "Heute", "woche": "Diese Woche", "monat": "Dieser Monat"}
NEAR = 0.8


# ---------------------------------------------------------------- Max-Kombi / Sperre
def max_kombi():
    """Limit in ganzen EUR pro Kontakt (0 = kein Limit)."""
    try:
        return max(0, int(S.get("max_kombi_g") or 0))
    except ValueError:
        return 0


def open_cents(c):
    """Offene Forderungen (verliehen) an diesen Kontakt in Cent; ausgeschlossene Einträge zählen nicht."""
    return sum(max(0, svc.evaluate(e).saldo) for e in c.entries
               if e.direction == "give" and not e.exclude_from_total)


def kombi_state(c):
    limit, open_c = max_kombi() * 100, open_cents(c)
    if not limit:
        state = "ok"
    elif open_c > limit:
        state = "over"
    elif open_c >= limit * NEAR:
        state = "near"
    else:
        state = "ok"
    return state, open_c, limit


def lock_info(c):
    if c.lock_permanent:
        return "dauerhaft gesperrt"
    if c.lock_until and c.lock_until >= today_berlin():
        return f"gesperrt bis {fmt_date(c.lock_until)}"
    return None


def _contacts():
    return Session.scalars(select(Contact).where(Contact.user_id == g.user.id).order_by(Contact.first_name)).all()


@bp.before_app_request
def enforce_entry_rules():
    if request.endpoint != "main.entry_new" or request.method != "POST" or not g.get("user"):
        return None
    cid = request.form.get("contact_id", type=int)
    c = Session.get(Contact, cid) if cid else None
    if not c or c.user_id != g.user.id:
        return None

    def again(code, stage=0):
        return render_template("entry_form.html", f=request.form, contacts=_contacts(), edit=False,
                               confirm_stage=stage), code

    lk = lock_info(c)
    if lk:
        flash(f"Neue Einträge für {c.display} sind blockiert ({lk}).", "error")
        return again(400)
    limit = max_kombi() * 100
    if limit and request.form.get("direction") == "give":
        try:
            new_c = parse_eur(request.form.get("amount"))
        except ValueError:
            return None
        if new_c < 1:
            return None
        total = open_cents(c) + new_c
        if total > limit:
            stage = request.form.get("confirm_max", type=int, default=0)
            if stage < 2:
                flash(f"Max-Kombi überschritten: {c.display} hätte {fmt_eur(total)} offen (Limit {fmt_eur(limit)}). "
                      f"Zum Fortfahren erneut speichern (Bestätigung {stage + 1}/2).", "error")
                return again(200, stage + 1)
        elif total >= limit * NEAR:
            flash(f"Achtung: {c.display} liegt mit {fmt_eur(total)} nah am Max-Kombi-Limit ({fmt_eur(limit)}).", "warn")
    return None


@bp.app_context_processor
def inject_v2():
    return {"kombi_state": kombi_state, "lock_info": lock_info}


def _own_contact(cid):
    c = Session.get(Contact, cid)
    if not c or c.user_id != g.user.id:
        abort(404)
    return c


@bp.route("/contacts/<int:cid>/lock", methods=["GET", "POST"])
@login_required
def contact_lock(cid):
    c = _own_contact(cid)
    if request.method == "POST":
        mode = request.form.get("mode")
        if mode == "none":
            c.lock_permanent, c.lock_until = False, None
        elif mode == "permanent":
            c.lock_permanent, c.lock_until = True, None
        elif mode == "until":
            try:
                d = parse_date(request.form.get("until"))
                if d < today_berlin():
                    raise ValueError("Das Datum darf nicht in der Vergangenheit liegen.")
            except ValueError as exc:
                flash(str(exc), "error")
                return render_template("contact_lock.html", c=c, f=request.form), 400
            c.lock_permanent, c.lock_until = False, d
        else:
            abort(400)
        Session.commit()
        flash("Sperre gespeichert.", "ok")
        return redirect(url_for("main.contacts"))
    mode = "permanent" if c.lock_permanent else ("until" if c.lock_until else "none")
    return render_template("contact_lock.html", c=c,
                           f={"mode": mode, "until": c.lock_until.isoformat() if c.lock_until else ""})


@bp.post("/admin/max-kombi")
@admin_required
def max_kombi_save():
    try:
        v = parse_int((request.form.get("max_kombi") or "0").strip(), 0, 1000000, "Max-Kombi")
    except ValueError as exc:
        flash(str(exc), "error")
        return redirect(url_for("admin.config"))
    S.set_("max_kombi_g", str(v))
    Session.commit()
    flash("Max-Kombi gespeichert." if v else "Max-Kombi deaktiviert (0 = kein Limit).", "ok")
    return redirect(url_for("admin.config"))


# ---------------------------------------------------------------- Cashflow
def _own_cash(eid):
    e = Session.get(CashEntry, eid)
    if not e or e.user_id != g.user.id:
        abort(404)
    return e


def _from_payment(e):
    """Wenn der Cashflow-Eintrag aus einer Tilgung stammt: Flash + Redirect zur Leihe, sonst None."""
    src = paycash.source_map([e.id]).get(e.id)
    if src is None:
        return None
    flash("Dieser Eintrag stammt aus einer Tilgung und kann nur dort geändert oder gelöscht werden.", "error")
    return redirect(url_for("main.entry_detail", eid=src))


def parse_cash_form(form):
    errors, d = [], {}
    d["direction"] = form.get("direction")
    if d["direction"] not in DIRS:
        errors.append("Bitte Einnahme oder Ausgabe wählen.")
    try:
        d["amount_cents"] = parse_eur(form.get("amount"))
        if d["amount_cents"] <= 0:
            errors.append("Der Betrag muss größer als 0 sein.")
    except ValueError as exc:
        errors.append(str(exc))
    try:
        d["occurred_on"] = parse_date(form.get("occurred_on"))
    except ValueError as exc:
        errors.append(str(exc))
    d["note"] = (form.get("note") or "").strip()[:200] or None
    raw = (form.get("pieces") or "").strip().lower().rstrip("g").strip()
    d["pieces"] = None
    if raw:
        try:
            d["pieces"] = parse_quantity(raw, lo=Decimal("0"), label="Menge")
        except ValueError as exc:
            errors.append(str(exc))
    cid = form.get("contact_id", type=int)
    d["contact_id"] = None
    if cid:
        c = Session.get(Contact, cid)
        if not c or c.user_id != g.user.id:
            errors.append("Ungültiger Kontakt.")
        else:
            d["contact_id"] = cid
    return d, errors


def _stock_id(form, direction):
    """Gewählter Bestandsartikel; bei Ausgabe nur mit gesetztem Haken."""
    sid = form.get("stock_item_id", type=int)
    if not sid:
        return None
    if direction == "out" and not form.get("stock_link"):
        return None
    return sid


def _form_ctx():
    return dict(DIRS=DIRS, contacts=_contacts(), stock_items=inventory.items_for(g.user.id))


def _range(z, today):
    if z == "tag":
        y = today - timedelta(days=1)
        return today, today, y, y
    if z == "woche":
        s = today - timedelta(days=today.weekday())
        e = s + timedelta(days=6)
        return s, e, s - timedelta(days=7), e - timedelta(days=7)
    s = today.replace(day=1)
    e = s.replace(day=calendar.monthrange(s.year, s.month)[1])
    pe = s - timedelta(days=1)
    return s, e, pe.replace(day=1), pe


def _fetch(uid, a, b):
    return Session.scalars(select(CashEntry).where(
        CashEntry.user_id == uid, CashEntry.occurred_on >= a, CashEntry.occurred_on <= b)
        .order_by(CashEntry.occurred_on.desc(), CashEntry.id.desc())).all()


def _sums(rows):
    i = sum(r.amount_cents for r in rows if r.direction == "in")
    o = sum(r.amount_cents for r in rows if r.direction == "out")
    return {"in": i, "out": o, "net": i - o}


def cashflow_stats(uid, z, top):
    today = today_berlin()
    s, e, ps, pe = _range(z, today)
    rows = _fetch(uid, s, e)
    prev_rows = _fetch(uid, ps, pe)
    cur, prev = _sums(rows), _sums(prev_rows)
    repaid_ids = set(paycash.source_map([r.id for r in rows]))
    cur["repaid_loans"] = sum(r.amount_cents for r in rows if r.id in repaid_ids)
    cur["in_adjusted"] = cur["in"] - cur["repaid_loans"]
    prev_ids = [r.id for r in prev_rows]
    prev_repaid_ids = set(paycash.source_map(prev_ids))
    prev_repaid = sum(r.amount_cents for r in prev_rows if r.id in prev_repaid_ids)
    prev["repaid_loans"] = prev_repaid
    prev["in_adjusted"] = prev["in"] - prev_repaid
    elapsed, total = (min(today, e) - s).days + 1, (e - s).days + 1
    forecast = None
    if total > 1 and 0 < elapsed < total:
        forecast = {k: round(cur[k] / elapsed * total) for k in ("in", "out")}
        forecast["net"] = forecast["in"] - forecast["out"]
    hist = _fetch(uid, today - timedelta(days=89), today)
    last30 = [r for r in hist if r.occurred_on > today - timedelta(days=30)]
    avg = {k: round(v / 30) for k, v in _sums(last30).items()}
    mean = {}
    for d in DIRS:
        v = [r.amount_cents for r in hist if r.direction == d]
        mean[d] = sum(v) / len(v) if len(v) >= 5 else None
    anomalies = [r for r in rows if mean[r.direction] and r.amount_cents > 2 * mean[r.direction]]
    tops, sources = {}, {}
    for d in DIRS:
        tops[d] = sorted([r for r in rows if r.direction == d], key=lambda r: -r.amount_cents)[:top]
        agg = {}
        for r in rows:
            if r.direction != d:
                continue
            label = r.note or "(ohne Angabe)"
            a = agg.setdefault(label.lower(), [label, 0, 0])
            a[1] += r.amount_cents
            a[2] += 1
        sources[d] = sorted(agg.values(), key=lambda a: -a[1])[:top]
    return dict(s=s, e=e, rows=rows, cur=cur, prev=prev, forecast=forecast, avg=avg,
                anomalies=anomalies, tops=tops, sources=sources)


@bp.get("/cashflow")
@login_required
def cashflow():
    z = request.args.get("zeitraum")
    z = z if z in ZEIT else "monat"
    try:
        top = min(10, max(1, int(request.args.get("top", "5"))))
    except ValueError:
        top = 5
    stats = cashflow_stats(g.user.id, z, top)
    return render_template("cashflow.html", z=z, top=top, ZEIT=ZEIT, DIRS=DIRS,
                           from_payment=paycash.source_map([r.id for r in stats["rows"]]), **stats)


@bp.route("/cashflow/new", methods=["GET", "POST"])
@login_required
def cash_new():
    if request.method == "POST":
        d, errors = parse_cash_form(request.form)
        sid = _stock_id(request.form, d.get("direction"))
        warn = None
        if sid and not errors:
            err, warn = inventory.check_cash(g.user.id, sid, d["direction"], d["pieces"])
            if err:
                errors.append(err)
        if errors:
            for m in errors:
                flash(m, "error")
            return render_template("cashflow_form.html", f=request.form, edit=False, **_form_ctx()), 400
        e = CashEntry(user_id=g.user.id, **d)
        Session.add(e)
        Session.flush()
        inventory.sync_cash(e, sid)
        notes = raffle.apply_to_entry(e, request.form)
        Session.commit()
        match_entry("cashflow", amount_cents=e.amount_cents, quantity=e.pieces, stock_item_id=sid)
        match_entry("cashflow", amount_cents=e.amount_cents, quantity=e.pieces, stock_item_id=sid)
        if warn:
            flash(warn, "warn")
        flash("Eintrag gespeichert.", "ok")
        for note_text, note_cat in notes:
            flash(note_text, note_cat)
        return redirect(url_for("v2.cashflow"))
    f = {"direction": request.args.get("typ", "out"), "occurred_on": today_berlin().isoformat()}
    return render_template("cashflow_form.html", f=f, edit=False, **_form_ctx())


@bp.route("/cashflow/<int:eid>/edit", methods=["GET", "POST"])
@login_required
def cash_edit(eid):
    e = _own_cash(eid)
    blocked = _from_payment(e)
    if blocked:
        return blocked
    if request.method == "POST":
        d, errors = parse_cash_form(request.form)
        sid = _stock_id(request.form, d.get("direction"))
        warn = None
        if sid and not errors:
            err, warn = inventory.check_cash(g.user.id, sid, d["direction"], d["pieces"], entry_id=e.id)
            if err:
                errors.append(err)
        if errors:
            for m in errors:
                flash(m, "error")
            return render_template("cashflow_form.html", f=request.form, edit=True, entry_id=eid, **_form_ctx()), 400
        for k, v in d.items():
            setattr(e, k, v)
        Session.flush()
        inventory.sync_cash(e, sid)
        notes = raffle.apply_to_entry(e, request.form)
        Session.commit()
        if warn:
            flash(warn, "warn")
        flash("Eintrag gespeichert.", "ok")
        for note_text, note_cat in notes:
            flash(note_text, note_cat)
        return redirect(url_for("v2.cashflow"))
    cents = e.amount_cents
    link = inventory.link_of(e.id)
    f = {"direction": e.direction, "occurred_on": e.occurred_on.isoformat(),
         "amount": f"{cents // 100},{cents % 100:02d}", "note": e.note or "",
         "contact_id": e.contact_id or "",
         "pieces": fmt_quantity(e.pieces) if e.pieces is not None else "",
         "stock_item_id": link.item_id if link else "", "stock_link": "1" if link else ""}
    return render_template("cashflow_form.html", f=f, edit=True, entry_id=eid, **_form_ctx())


@bp.post("/cashflow/<int:eid>/delete")
@login_required
def cash_delete(eid):
    e = _own_cash(eid)
    blocked = _from_payment(e)
    if blocked:
        return blocked
    inventory.unlink(e.id)
    raffle.remove_for_entry(e.id, detach=True)
    Session.delete(e)
    Session.commit()
    flash("Eintrag gelöscht.", "ok")
    return redirect(url_for("v2.cashflow"))
