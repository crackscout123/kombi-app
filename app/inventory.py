"""Inventar/Bestand: eigenständiges Modul (eigene Tabellen, eigener Blueprint).

Einbindung (in app/__init__.py):
    nach migrations.run(engine):  inventory.ensure_schema(engine)
    bei den Blueprints:           app.register_blueprint(inventory.bp)

Cashflow-Anbindung: Tabelle stock_links (ein Cashflow-Eintrag <-> eine Bestandsbuchung).
Einnahme bucht Menge vom Bestand ab, Ausgabe (nur wenn gewünscht) bucht sie zu. Mengen sind in g.
"""
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation

from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for
from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, Numeric, String, inspect, select, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base, Session
from .models import CashEntry  # noqa: F401  (Tabelle cash_entries für den ForeignKey)
from .security import login_required

bp = Blueprint("inventory", __name__, url_prefix="/inventory")
Q = Decimal("0.001")


def _now():
    return datetime.now(timezone.utc)


@bp.app_template_filter("qty")
def qty(v):
    """Decimal ohne Exponent und ohne überflüssige Nullen (100, 2.5)."""
    return "" if v is None else format(Decimal(v).normalize(), "f")


@bp.app_template_filter("dqty")
def dqty(v):
    """Wie qty, aber mit Vorzeichen (+5, -2)."""
    return "" if v is None else format(Decimal(v).normalize(), "+f")


class StockItem(Base):
    __tablename__ = "stock_items"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    name: Mapped[str] = mapped_column(String(120))
    unit: Mapped[str] = mapped_column(String(16), default="g")
    quantity: Mapped[Decimal] = mapped_column(Numeric(14, 3), default=Decimal("0"))
    min_quantity: Mapped[Decimal] = mapped_column(Numeric(14, 3), default=Decimal("0"))
    block_on_shortage: Mapped[bool] = mapped_column(Boolean, default=False)
    note: Mapped[str | None] = mapped_column(String(500))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    movements = relationship("StockMovement", cascade="all, delete-orphan", order_by="StockMovement.id.desc()")

    @property
    def low(self):
        return self.min_quantity > 0 and self.quantity <= self.min_quantity


class StockMovement(Base):
    __tablename__ = "stock_movements"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("stock_items.id"), index=True)
    delta: Mapped[Decimal] = mapped_column(Numeric(14, 3))
    reason: Mapped[str | None] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)


class StockLink(Base):
    """Verknüpfung Cashflow-Eintrag -> Bestandsbuchung (delta = tatsächlich gebuchte Änderung)."""
    __tablename__ = "stock_links"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    cash_entry_id: Mapped[int] = mapped_column(ForeignKey("cash_entries.id", ondelete="CASCADE"), unique=True, index=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("stock_items.id", ondelete="CASCADE"), index=True)
    delta: Mapped[Decimal] = mapped_column(Numeric(14, 3))


def ensure_schema(engine):
    Base.metadata.create_all(engine, tables=[StockItem.__table__, StockMovement.__table__, StockLink.__table__])
    with engine.begin() as conn:
        cols = {c["name"] for c in inspect(conn).get_columns("stock_items")}
        if "block_on_shortage" not in cols:
            false = "FALSE" if conn.dialect.name == "postgresql" else "0"
            conn.execute(text(f"ALTER TABLE stock_items ADD COLUMN block_on_shortage BOOLEAN NOT NULL DEFAULT {false}"))


# ---------------------------------------------------------------- Cashflow-Anbindung
def items_for(user_id):
    return Session.scalars(select(StockItem).where(StockItem.user_id == user_id).order_by(StockItem.name)).all()


def link_of(entry_id):
    return Session.scalar(select(StockLink).where(StockLink.cash_entry_id == entry_id))


def check_cash(user_id, item_id, direction, pieces, entry_id=None):
    """Prüft eine geplante Buchung. Gibt (fehler, warnung) zurück."""
    it = Session.get(StockItem, item_id)
    if not it or it.user_id != user_id:
        return "Ungültiger Artikel.", None
    if not pieces or pieces <= 0:
        return "Für die Bestandsbuchung wird eine Menge größer als 0 benötigt.", None
    if direction == "in":
        avail = it.quantity
        old = link_of(entry_id) if entry_id else None
        if old and old.item_id == it.id:
            avail -= old.delta  # bisherige Buchung dieses Eintrags würde zurückgebucht
        if pieces > avail:
            msg = f"Bestand von {it.name} reicht nicht: {qty(avail)} {it.unit} vorhanden, {qty(pieces)} {it.unit} benötigt."
            return (msg, None) if it.block_on_shortage else (None, msg)
    return None, None


def unlink(entry_id):
    """Bucht eine bestehende Verknüpfung zurück und entfernt sie."""
    old = link_of(entry_id)
    if not old:
        return
    it = Session.get(StockItem, old.item_id)
    if it:
        it.quantity -= old.delta
        Session.add(StockMovement(item_id=it.id, delta=-old.delta, reason=f"Storno Cashflow #{entry_id}"))
    Session.delete(old)
    Session.flush()


def sync_cash(entry, item_id):
    """Stellt die Bestandsbuchung für einen Cashflow-Eintrag her (alte zurückbuchen, neue buchen)."""
    unlink(entry.id)
    if not item_id:
        return
    it = Session.get(StockItem, item_id)
    sale = entry.direction == "in"
    delta = -entry.pieces if sale else entry.pieces
    it.quantity += delta
    Session.add(StockMovement(item_id=it.id, delta=delta,
                              reason=f"Cashflow #{entry.id} ({'Verkauf' if sale else 'Wareneingang'})"))
    Session.add(StockLink(cash_entry_id=entry.id, item_id=it.id, delta=delta))


# ---------------------------------------------------------------- Inventar-Seiten
def _dec(raw, label, allow_negative=False):
    try:
        v = Decimal((raw or "0").strip().replace(",", ".") or "0").quantize(Q)
    except InvalidOperation:
        raise ValueError(f"{label}: ungültige Zahl.")
    if (v < 0 and not allow_negative) or abs(v) > Decimal("99999999"):
        raise ValueError(f"{label}: Wert außerhalb des erlaubten Bereichs.")
    return v


def _own(iid):
    it = Session.get(StockItem, iid)
    if not it or it.user_id != g.user.id:
        abort(404)
    return it


def _parse(form):
    errors, d = [], {}
    d["name"] = (form.get("name") or "").strip()[:120]
    if not d["name"]:
        errors.append("Name fehlt.")
    d["unit"] = (form.get("unit") or "g").strip()[:16] or "g"
    d["note"] = (form.get("note") or "").strip()[:500] or None
    d["block_on_shortage"] = bool(form.get("block_on_shortage"))
    for key, label in (("quantity", "Bestand"), ("min_quantity", "Mindestbestand")):
        try:
            d[key] = _dec(form.get(key), label)
        except ValueError as exc:
            errors.append(str(exc))
    return d, errors


@bp.get("/")
@login_required
def index():
    q = (request.args.get("q") or "").strip()
    stmt = select(StockItem).where(StockItem.user_id == g.user.id).order_by(StockItem.name)
    if q:
        stmt = stmt.where(StockItem.name.ilike(f"%{q}%"))
    items = Session.scalars(stmt).all()
    if request.args.get("low"):
        items = [i for i in items if i.low]
    return render_template("inventory.html", items=items, q=q, low=bool(request.args.get("low")))


@bp.route("/new", methods=["GET", "POST"])
@login_required
def new():
    if request.method == "POST":
        d, errors = _parse(request.form)
        if errors:
            for m in errors:
                flash(m, "error")
            return render_template("inventory_form.html", f=request.form, edit=False), 400
        it = StockItem(user_id=g.user.id, **d)
        Session.add(it)
        Session.flush()
        if it.quantity:
            Session.add(StockMovement(item_id=it.id, delta=it.quantity, reason="Anfangsbestand"))
        Session.commit()
        flash("Artikel angelegt.", "ok")
        return redirect(url_for("inventory.detail", iid=it.id))
    return render_template("inventory_form.html", f={"unit": "g"}, edit=False)


@bp.get("/<int:iid>")
@login_required
def detail(iid):
    return render_template("inventory_item.html", it=_own(iid))


@bp.route("/<int:iid>/edit", methods=["GET", "POST"])
@login_required
def edit(iid):
    it = _own(iid)
    if request.method == "POST":
        d, errors = _parse(request.form)
        if errors:
            for m in errors:
                flash(m, "error")
            return render_template("inventory_form.html", f=request.form, edit=True, it=it), 400
        diff = d.pop("quantity") - it.quantity
        for k, v in d.items():
            setattr(it, k, v)
        if diff:
            it.quantity += diff
            Session.add(StockMovement(item_id=it.id, delta=diff, reason="Korrektur (Bearbeitung)"))
        Session.commit()
        flash("Gespeichert.", "ok")
        return redirect(url_for("inventory.detail", iid=it.id))
    f = {k: getattr(it, k) or "" for k in ("name", "unit", "note")}
    f["quantity"], f["min_quantity"] = qty(it.quantity), qty(it.min_quantity)
    f["block_on_shortage"] = "1" if it.block_on_shortage else ""
    return render_template("inventory_form.html", f=f, edit=True, it=it)


@bp.post("/<int:iid>/adjust")
@login_required
def adjust(iid):
    it = _own(iid)
    try:
        delta = _dec(request.form.get("delta"), "Änderung", allow_negative=True)
    except ValueError as exc:
        flash(str(exc), "error")
        return redirect(url_for("inventory.detail", iid=iid))
    if delta == 0:
        flash("Änderung darf nicht 0 sein.", "error")
    elif it.quantity + delta < 0:
        flash("Bestand würde negativ werden.", "error")
    else:
        it.quantity += delta
        Session.add(StockMovement(item_id=it.id, delta=delta,
                                  reason=(request.form.get("reason") or "").strip()[:200] or None))
        Session.commit()
        flash("Bestand angepasst.", "ok")
    return redirect(url_for("inventory.detail", iid=iid))


@bp.post("/<int:iid>/delete")
@login_required
def delete(iid):
    Session.delete(_own(iid))
    Session.commit()
    flash("Artikel gelöscht.", "ok")
    return redirect(url_for("inventory.index"))
