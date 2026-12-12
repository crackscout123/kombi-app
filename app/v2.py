import calendar
from datetime import timedelta

from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for
from sqlalchemy import select

from . import appsettings as S
from .db import Session
from .models import CashEntry, Contact
from .security import admin_required, login_required
from .util import parse_date, parse_eur, parse_int, today_berlin, fmt_date

bp = Blueprint("v2", __name__)
DIRS = {"in": "Einnahme", "out": "Ausgabe"}
ZEIT = {"tag": "Heute", "woche": "Diese Woche", "monat": "Dieser Monat"}
NEAR = 0.8


# ---------------------------------------------------------------- Max-Kombi / Sperre
def max_kombi():
    try:
        return max(0, int(S.get("max_kombi_g") or 0))
    except ValueError:
        return 0


def open_grams(c):
    total = 0
    for e in c.entries:
        if e.direction == "give" and e.category == "item":
            back = sum(p.units for p in e.payments if p.kind == "return")
            total += max(0, (e.quantity or 0) - back)
    return total


def kombi_state(c):
    limit, grams = max_kombi(), open_grams(c)
    if not limit:
        state = "ok"
    elif grams > limit:
        state = "over"
    elif grams >= limit * NEAR:
        state = "near"
    else:
        state = "ok"
    return state, grams, limit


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
    limit = max_kombi()
    if limit and request.form.get("direction") == "give" and request.form.get("category") == "item":
        try:
            qty = int((request.form.get("quantity") or "").strip())
        except ValueError:
            return None
        if qty < 1:
            return None
        total = open_grams(c) + qty
        if total > limit:
            stage = request.form.get("confirm_max", type=int, default=0)
            if stage < 2:
                flash(f"Max-Kombi überschritten: {c.display} hätte {total}g offen (Limit {limit}g). "
                      f"Zum Fortfahren erneut speichern (Bestätigung {stage + 1}/2).", "error")
                return again(200, stage + 1)
        elif total >= limit * NEAR:
            flash(f"Achtung: {c.display} liegt mit {total}g nah am Max-Kombi-Limit ({limit}g).", "warn")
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
    mode = "permanent" if c.lock_permanent else ("until" if