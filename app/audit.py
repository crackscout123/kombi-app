"""Audit-Log: protokolliert automatisch Anlegen, Ändern und Löschen (wer, wann, wo, wie, was).

Funktionsweise: SQLAlchemy-Events (after_insert/update/delete) schreiben in derselben Transaktion eine Zeile
in `audit_log`. Dadurch gibt es keine Änderung ohne Protokolleintrag und kein Eintrag bei Rollback.
Passwort-Hashes werden nie protokolliert. Die Tabelle wird nur gelesen (keine Lösch-/Bearbeiten-Route).

Einbindung (app/__init__.py): audit.ensure_schema(engine) nach inventory.ensure_schema(engine)
und audit.bp bei den Blueprints registrieren.
"""
import json
import logging
from datetime import date, datetime
from decimal import Decimal
from typing import Optional

from flask import Blueprint, g, has_request_context, render_template, request
from sqlalchemy import DateTime, Integer, String, Text, event, inspect as sa_inspect, select
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base, Session
from .inventory import StockItem, StockLink, StockMovement
from .models import CashEntry, Contact, Entry, Payment, Setting, User
from .security import client_ip, login_required
from .util import utcnow

log = logging.getLogger("kombi.audit")
bp = Blueprint("audit", __name__, url_prefix="/audit")
PER_PAGE = 50

TABLES = {"entries": "Leihe", "payments": "Tilgung", "contacts": "Kontakt", "cash_entries": "Cashflow",
          "stock_items": "Inventar-Artikel", "stock_movements": "Bestandsbuchung",
          "stock_links": "Cashflow-Bestandsverknüpfung", "users": "Benutzer", "settings": "Einstellung"}
ACTIONS = {"create": "Angelegt", "update": "Geändert", "delete": "Gelöscht"}
MASK = {"password_hash", "token_hash", "code_hash"}
SKIP = {"created_at"}
SKIP_UPDATE = {"users": {"last_login_at", "session_version"}}  # Login-Rauschen
TRACKED = (Entry, Payment, Contact, CashEntry, StockItem, StockMovement, StockLink, User, Setting)


class AuditLog(Base):
    __tablename__ = "audit_log"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    actor_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    actor_name: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    owner_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    action: Mapped[str] = mapped_column(String(8))
    table_name: Mapped[str] = mapped_column(String(40), index=True)
    object_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    changes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    ip: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    user_agent: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    method: Mapped[Optional[str]] = mapped_column(String(8), nullable=True)
    path: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)


def ensure_schema(engine):
    Base.metadata.create_all(engine, tables=[AuditLog.__table__])


def _val(v):
    if v is None or isinstance(v, (bool, int)):
        return v
    if isinstance(v, Decimal):
        return format(v.normalize(), "f")
    if isinstance(v, (date, datetime)):
        return v.isoformat()
    return str(v)[:500]


def _field(key, v):
    if key in MASK:
        return "***" if v else None
    return _val(v)


def _snapshot(target):
    out = {}
    for a in sa_inspect(target).mapper.column_attrs:
        if a.key == "id" or a.key in SKIP:
            continue
        v = getattr(target, a.key)
        if v is not None:
            out[a.key] = _field(a.key, v)
    return out


def _diff(target, table):
    ins, skip, out = sa_inspect(target), SKIP | SKIP_UPDATE.get(table, set()), {}
    for a in ins.mapper.column_attrs:
        k = a.key
        if k in skip:
            continue
        h = ins.attrs[k].history
        if not h.has_changes():
            continue
        if k in MASK:
            out[k] = ["***", "*** (geändert)"]
            continue
        old = h.deleted[0] if h.deleted else None
        new = h.added[0] if h.added else getattr(target, k)
        o, n = _field(k, old), _field(k, new)
        if o != n:
            out[k] = [o, n]
    return out


def _owner(conn, obj):
    name = type(obj).__name__
    if name == "User":
        return obj.id
    uid = getattr(obj, "user_id", None)
    if uid is not None:
        return uid
    if name == "Payment":
        return conn.execute(select(Entry.user_id).where(Entry.id == obj.entry_id)).scalar()
    if name in ("StockMovement", "StockLink"):
        return conn.execute(select(StockItem.user_id).where(StockItem.id == obj.item_id)).scalar()
    return None


def _context():
    if not has_request_context():
        return {}
    u = g.get("user")
    return dict(actor_id=u.id if u else None, actor_name=u.username if u else None, ip=client_ip(),
                user_agent=(request.user_agent.string or "")[:255] or None, method=request.method,
                path=request.path[:255])


def _write(conn, action, target, changes):
    if action == "update" and not changes:
        return
    table = target.__table__.name
    oid = getattr(target, "key", None) if table == "settings" else getattr(target, "id", None)
    row = dict(created_at=utcnow(), owner_id=_owner(conn, target), action=action, table_name=table,
               object_id=None if oid is None else str(oid),
               changes=json.dumps(changes, ensure_ascii=False) if changes else None, **_context())
    conn.execute(AuditLog.__table__.insert().values(**row))


def _on_insert(mapper, conn, target):
    _write(conn, "create", target, _snapshot(target))


def _on_update(mapper, conn, target):
    _write(conn, "update", target, _diff(target, target.__table__.name))


def _on_delete(mapper, conn, target):
    _write(conn, "delete", target, _snapshot(target))


for _cls in TRACKED:
    event.listen(_cls, "after_insert", _on_insert)
    event.listen(_cls, "after_update", _on_update)
    event.listen(_cls, "after_delete", _on_delete)


def _decode(raw):
    try:
        return json.loads(raw) if raw else {}
    except ValueError:
        return {}


@bp.get("/")
@login_required
def index():
    try:
        page = max(1, int(request.args.get("seite", "1")))
    except ValueError:
        page = 1
    tbl, act = request.args.get("objekt"), request.args.get("aktion")
    who = (request.args.get("benutzer") or "").strip() if g.user.is_admin else ""
    stmt = select(AuditLog)
    if not g.user.is_admin:
        stmt = stmt.where(AuditLog.owner_id == g.user.id)
    if tbl in TABLES:
        stmt = stmt.where(AuditLog.table_name == tbl)
    if act in ACTIONS:
        stmt = stmt.where(AuditLog.action == act)
    if who:
        stmt = stmt.where(AuditLog.actor_name.ilike(f"%{who}%"))
    rows = Session.scalars(stmt.order_by(AuditLog.id.desc()).limit(PER_PAGE + 1).offset((page - 1) * PER_PAGE)).all()
    more = len(rows) > PER_PAGE
    items = [(r, _decode(r.changes)) for r in rows[:PER_PAGE]]
    return render_template("audit.html", items=items, page=page, more=more, TABLES=TABLES, ACTIONS=ACTIONS,
                           f_table=tbl if tbl in TABLES else None, f_action=act if act in ACTIONS else None, f_who=who)
