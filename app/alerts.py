from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation

from flask import Blueprint, abort, g, jsonify, redirect, render_template, request, session, url_for
from sqlalchemy import select

from .db import Session
from .models import Alert
from .security import login_required
from .util import parse_eur, parse_quantity

bp = Blueprint("alerts", __name__)
OPERATORS = {
    "eq": "gleich",
    "ne": "nicht gleich",
    "gt": "größer als",
    "gte": "größer oder gleich",
    "lt": "kleiner als",
    "lte": "kleiner oder gleich",
    "between": "zwischen",
}
LEVELS = ("note", "info", "warning", "alarm")


def _decimal(raw, parser):
    try:
        return parser(raw)
    except (InvalidOperation, ValueError):
        return None


def _matches_operator(value, operator, value1, value2=None):
    if operator is None:
        return True
    if value is None:
        return False
    try:
        value = Decimal(str(value))
        value1 = Decimal(str(value1))
    except (InvalidOperation, ValueError):
        return False
    if operator == "eq":
        return value == value1
    if operator == "ne":
        return value != value1
    if operator == "gt":
        return value > value1
    if operator == "gte":
        return value >= value1
    if operator == "lte":
        return value <= value1
    if operator == "lt":
        return value < value1
    if operator == "between":
        return value >= value1 and value <= Decimal(str(value2))
    return False


def alert_matches(rule, amount_cents=None, quantity=None, stock_item_id=None):
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    if not rule.active:
        return False
    if rule.starts_at and now < rule.starts_at:
        return False
    if rule.ends_at and now > rule.ends_at:
        return False
    if rule.eur_operator:
        if amount_cents is None:
            return False
        if not _matches_operator(
            Decimal(amount_cents or 0) / 100,
            rule.eur_operator,
            Decimal(rule.eur_value1_cents or 0) / 100,
            Decimal(rule.eur_value2_cents or 0) / 100 if rule.eur_value2_cents is not None else None,
        ):
            return False
    if rule.quantity_operator:
        if not _matches_operator(
            quantity,
            rule.quantity_operator,
            rule.quantity_value1,
            rule.quantity_value2,
        ):
            return False
    if rule.stock_mode == "include" and stock_item_id != rule.stock_item_id:
        return False
    if rule.stock_mode == "exclude" and stock_item_id == rule.stock_item_id:
        return False
    return True


def alert_is_active_by_time(rule):
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    if not rule.active:
        return False
    if rule.starts_at and now < rule.starts_at:
        return False
    if rule.ends_at and now > rule.ends_at:
        return False
    return True


def match_entry(scope, amount_cents=None, quantity=None, stock_item_id=None):
    """Prüft Eintrag-Alerts und merkt die passenden für die nächste Anzeige vor."""
    rules = Session.scalars(
        select(Alert).where(Alert.user_id == g.user.id, Alert.scope == scope, Alert.active.is_(True))
    ).all()
    pending = set(session.get("pending_alert_ids", []))
    for rule in rules:
        if alert_matches(rule, amount_cents, quantity, stock_item_id):
            pending.add(rule.id)
    session["pending_alert_ids"] = sorted(pending)


def _scope_matches(rule):
    if rule.scope == "system":
        return True
    if rule.scope == "page":
        return rule.page_key == request.endpoint
    return False


@bp.get("/alerts/active")
@login_required
def active():
    rules = Session.scalars(
        select(Alert).where(Alert.user_id == g.user.id, Alert.active.is_(True))
    ).all()
    pending = set(session.get("pending_alert_ids", []))
    dismissed = set(session.get("dismissed_alert_ids", []))
    items = []
    for rule in rules:
        if rule.scope in ("system", "page"):
            if not alert_is_active_by_time(rule):
                continue
        else:
            if not alert_is_active_by_time(rule):
                continue
        if rule.id in dismissed:
            continue
        if rule.scope in ("cashflow", "loan"):
            if rule.id not in pending:
                continue
        elif not _scope_matches(rule):
            continue
        items.append({"id": rule.id, "title": rule.title, "text": rule.text, "level": getattr(rule, "level", None) or "info"})
    return jsonify(alerts=items)


@bp.get("/alerts/preview/<scope>")
@login_required
def preview(scope):
    if scope not in ("cashflow", "loan"):
        return jsonify(alerts=[])
    amount_cents = None
    try:
        amount_cents = parse_eur(request.args.get("amount") or "") if request.args.get("amount") else None
    except (InvalidOperation, ValueError):
        amount_cents = None
    quantity = None
    quantity_raw = request.args.get("quantity")
    if quantity_raw:
        try:
            quantity = parse_quantity(quantity_raw)
        except (InvalidOperation, ValueError):
            quantity = None
    stock_item_id = request.args.get("stock_item_id", type=int)
    rules = Session.scalars(
        select(Alert).where(
            Alert.user_id == g.user.id,
            Alert.scope == scope,
            Alert.active.is_(True),
        )
    ).all()
    items = []
    for rule in rules:
        if alert_matches(rule, amount_cents, quantity, stock_item_id):
            items.append({"id": rule.id, "title": rule.title, "text": rule.text, "level": getattr(rule, "level", None) or "info"})
    return jsonify(alerts=items)


@bp.post("/alerts/<int:alert_id>/dismiss")
@login_required
def dismiss(alert_id):
    rule = Session.get(Alert, alert_id)
    if not rule or rule.user_id != g.user.id:
        abort(404)
    dismissed = set(session.get("dismissed_alert_ids", []))
    dismissed.add(alert_id)
    session["dismissed_alert_ids"] = sorted(dismissed)
    pending = set(session.get("pending_alert_ids", []))
    pending.discard(alert_id)
    session["pending_alert_ids"] = sorted(pending)
    return jsonify(ok=True)


def _parse_datetime(raw):
    raw = (raw or "").strip()
    if not raw:
        return None
    return datetime.strptime(raw, "%Y-%m-%dT%H:%M")


@bp.route("/alerts/manage", methods=["GET", "POST"])
@login_required
def manage():
    if request.method == "POST":
        title = (request.form.get("title") or "").strip()[:120]
        text = (request.form.get("text") or "").strip()[:500]
        level = request.form.get("level") or "info"
        scope = request.form.get("scope") or "system"
        page_key = (request.form.get("page_key") or "").strip()[:80] or None
        permanent = request.form.get("duration") == "permanent"
        errors = []
        if not title or not text:
            errors.append("Titel und Text sind erforderlich.")
        if level not in LEVELS:
            errors.append("Ungültige Alert-Stufe.")
        if scope not in ("system", "page", "cashflow", "loan"):
            errors.append("Ungültiger Anwendungsbereich.")
        if scope == "page" and not page_key:
            errors.append("Für einen Seiten-Alert wird eine Seite benötigt.")
        eur_operator = request.form.get("eur_operator") or None
        eur_value1 = None
        eur_value2 = None
        if eur_operator:
            try:
                eur_value1 = parse_eur(request.form.get("eur_value1") or "0")
                eur_value2 = parse_eur(request.form.get("eur_value2") or "0") if eur_operator == "between" else None
                if eur_operator == "between" and eur_value2 < eur_value1:
                    errors.append("Der EUR-Maximalwert muss größer oder gleich dem Minimalwert sein.")
            except (InvalidOperation, ValueError) as exc:
                errors.append(str(exc))
        quantity_operator = request.form.get("quantity_operator") or None
        quantity_value1 = quantity_value2 = None
        if quantity_operator:
            try:
                quantity_value1 = parse_quantity(request.form.get("quantity_value1") or "0")
                quantity_value2 = parse_quantity(request.form.get("quantity_value2") or "0") if quantity_operator == "between" else None
                if quantity_operator == "between" and quantity_value2 < quantity_value1:
                    errors.append("Der Mengen-Maximalwert muss größer oder gleich dem Minimalwert sein.")
            except (InvalidOperation, ValueError) as exc:
                errors.append(str(exc))
        stock_mode = request.form.get("stock_mode") or "all"
        stock_item_id = request.form.get("stock_item_id", type=int)
        if stock_mode not in ("all", "include", "exclude"):
            errors.append("Ungültige Bestandsauswahl.")
        if stock_mode != "all" and not stock_item_id:
            errors.append("Für eine Bestandsbeschränkung wird ein Artikel benötigt.")
        starts_at = _parse_datetime(request.form.get("starts_at"))
        ends_at = _parse_datetime(request.form.get("ends_at")) if not permanent else None
        if starts_at and ends_at and ends_at < starts_at:
            errors.append("Das Enddatum muss nach dem Startdatum liegen.")
        if not permanent and not ends_at:
            errors.append("Für einen zeitlich begrenzten Alert wird ein Enddatum benötigt.")
        if not errors:
            rule = Alert(
                user_id=g.user.id,
                title=title,
                text=text,
                level=level,
                scope=scope,
                page_key=page_key,
                active=True,
                permanent=permanent,
                starts_at=starts_at,
                ends_at=ends_at,
                eur_operator=eur_operator,
                eur_value1_cents=eur_value1,
                eur_value2_cents=eur_value2,
                quantity_operator=quantity_operator,
                quantity_value1=quantity_value1,
                quantity_value2=quantity_value2,
                stock_mode=stock_mode,
                stock_item_id=stock_item_id,
            )
            Session.add(rule)
            Session.commit()
            return redirect(url_for("alerts.manage"))
        for error in errors:
            from flask import flash
            flash(error, "error")
    rules = Session.scalars(
        select(Alert).where(Alert.user_id == g.user.id).order_by(Alert.created_at.desc())
    ).all()
    from .inventory import items_for
    return render_template(
        "alerts.html",
        rules=rules,
        operators=OPERATORS,
        stock_items=items_for(g.user.id),
        support=False,
    )


@bp.route("/alerts/<int:alert_id>/edit", methods=["GET", "POST"])
@login_required
def edit(alert_id):
    rule = Session.get(Alert, alert_id)
    if not rule or rule.user_id != g.user.id:
        abort(404)
    if request.method == "POST":
        rule.title = (request.form.get("title") or "").strip()[:120]
        rule.text = (request.form.get("text") or "").strip()[:500]
        rule.level = request.form.get("level") or "info"
        rule.scope = request.form.get("scope") or "system"
        rule.page_key = (request.form.get("page_key") or "").strip()[:80] or None
        rule.permanent = request.form.get("duration") == "permanent"
        rule.active = True
        errors = []
        if not rule.title or not rule.text:
            errors.append("Titel und Text sind erforderlich.")
        if rule.level not in LEVELS:
            errors.append("Ungültige Alert-Stufe.")
        if rule.scope not in ("system", "page", "cashflow", "loan"):
            errors.append("Ungültiger Anwendungsbereich.")
        if rule.scope == "page" and not rule.page_key:
            errors.append("Für einen Seiten-Alert wird eine Seite benötigt.")

        rule.eur_operator = request.form.get("eur_operator") or None
        rule.eur_value1_cents = None
        rule.eur_value2_cents = None
        if rule.eur_operator:
            try:
                rule.eur_value1_cents = parse_eur(request.form.get("eur_value1") or "0")
                if rule.eur_operator == "between":
                    rule.eur_value2_cents = parse_eur(request.form.get("eur_value2") or "0")
                    if rule.eur_value2_cents < rule.eur_value1_cents:
                        errors.append("Der EUR-Maximalwert muss größer oder gleich dem Minimalwert sein.")
            except (InvalidOperation, ValueError) as exc:
                errors.append(str(exc))

        rule.quantity_operator = request.form.get("quantity_operator") or None
        rule.quantity_value1 = None
        rule.quantity_value2 = None
        if rule.quantity_operator:
            try:
                rule.quantity_value1 = parse_quantity(request.form.get("quantity_value1") or "0")
                if rule.quantity_operator == "between":
                    rule.quantity_value2 = parse_quantity(request.form.get("quantity_value2") or "0")
                    if rule.quantity_value2 < rule.quantity_value1:
                        errors.append("Der Mengen-Maximalwert muss größer oder gleich dem Minimalwert sein.")
            except (InvalidOperation, ValueError) as exc:
                errors.append(str(exc))

        rule.stock_mode = request.form.get("stock_mode") or "all"
        rule.stock_item_id = request.form.get("stock_item_id", type=int)
        if rule.stock_mode not in ("all", "include", "exclude"):
            errors.append("Ungültige Bestandsauswahl.")
        if rule.stock_mode != "all" and not rule.stock_item_id:
            errors.append("Für eine Bestandsbeschränkung wird ein Artikel benötigt.")

        rule.starts_at = _parse_datetime(request.form.get("starts_at"))
        rule.ends_at = _parse_datetime(request.form.get("ends_at")) if not rule.permanent else None
        if rule.starts_at and rule.ends_at and rule.ends_at < rule.starts_at:
            errors.append("Das Enddatum muss nach dem Startdatum liegen.")
        if not rule.permanent and not rule.ends_at:
            errors.append("Für einen zeitlich begrenzten Alert wird ein Enddatum benötigt.")
        if not errors:
            Session.commit()
            return redirect(url_for("alerts.manage"))
        for error in errors:
            from flask import flash
            flash(error, "error")

    from .inventory import items_for
    return render_template(
        "alert_edit.html",
        rule=rule,
        operators=OPERATORS,
        stock_items=items_for(g.user.id),
        support=False,
    )


@bp.post("/alerts/<int:alert_id>/toggle")
@login_required
def toggle(alert_id):
    rule = Session.get(Alert, alert_id)
    if not rule or rule.user_id != g.user.id:
        abort(404)
    rule.active = not rule.active
    Session.commit()
    return redirect(url_for("alerts.manage"))


@bp.post("/alerts/<int:alert_id>/delete")
@login_required
def delete(alert_id):
    rule = Session.get(Alert, alert_id)
    if not rule or rule.user_id != g.user.id:
        abort(404)
    Session.delete(rule)
    Session.commit()
    return redirect(url_for("alerts.manage"))
