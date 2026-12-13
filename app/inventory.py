"""Inventar/Bestand: eigenständiges Modul (eigene Tabellen, eigener Blueprint).

Einbindung (2 Zeilen in app/__init__.py):
    nach migrations.run(engine):  inventory.ensure_schema(engine)
    bei den Blueprints:           app.register_blueprint(inventory.bp)
"""
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation

from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for
from sqlalchemy import DateTime, ForeignKey, Integer, Numeric, String, select
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base, Session
from .security import login_required

bp = Blueprint("inventory", __name__, url_prefix="/inventory")
Q = Decimal("0.001")


def _now():
    return datetime.now(timezone.utc)


class StockItem(Base):
    __tablename__ = "stock_items"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    name: Mapped[str] = mapped_column(String(120))
    sku: Mapped[str | None] = mapped_column(String(64))
    unit: Mapped[str] = mapped_column(String(16), default="Stk")
    quantity: Mapped[Decimal] = mapped_column(Numeric(14, 3), default=Decimal("0"))
    min_quantity: Mapped[Decimal] = mapped_column(Numeric(14, 3), default=Decimal("0"))
    location: Mapped[str | None] = mapped_column(String(120))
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


def ensure_schema(engine):
    Base.metadata.create_all(engine, tables=[StockItem.__table__, StockMovement.__table__])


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
    d["sku"] = (form.get("sku") or "").strip()[:64] or None
    d["unit"] = (form.get("unit") or "Stk").strip()[:16] or "Stk"
    d["location"] = (form.get("location") or "").strip()[:120] or None
    d["note"] = (form.get("note") or "").strip()[:500] or None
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
        like = f"%{q}%"
        stmt = stmt.where(StockItem.name.ilike(like) | StockItem.sku.ilike(like) | StockItem.location.ilike(like))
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
    return render_template("inventory_form.html", f={"unit": "Stk"}, edit=False)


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
    f = {k: getattr(it, k) or "" for k in ("name", "sku", "unit", "location", "note")}
    f["quantity"], f["min_quantity"] = it.quantity.normalize(), it.min_quantity.normalize()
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
