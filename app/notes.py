"""Notizen: Ordner, Notizen, letzte 3 Versionen (eigenes Modul, eigener Blueprint)."""
from datetime import datetime, timedelta, timezone

from flask import Blueprint, abort, g, jsonify, redirect, render_template, request, url_for
from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, Text, select
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base, Session
from .security import login_required

bp = Blueprint("notes", __name__, url_prefix="/notes")
KEEP_VERSIONS = 3
SNAPSHOT_GAP = timedelta(minutes=5)   # Autosave erzeugt höchstens alle 5 min eine Version
MAX_BODY = 100_000


def _now():
    return datetime.now(timezone.utc)


class NoteFolder(Base):
    __tablename__ = "note_folders"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    name: Mapped[str] = mapped_column(String(80))


class Note(Base):
    __tablename__ = "notes"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    folder_id: Mapped[int | None] = mapped_column(ForeignKey("note_folders.id", ondelete="SET NULL"), index=True)
    title: Mapped[str] = mapped_column(String(200), default="")
    body: Mapped[str] = mapped_column(Text, default="")
    pinned: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    versions = relationship("NoteVersion", cascade="all, delete-orphan", order_by="NoteVersion.id.desc()")


class NoteVersion(Base):
    __tablename__ = "note_versions"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    note_id: Mapped[int] = mapped_column(ForeignKey("notes.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(200), default="")
    body: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)


def ensure_schema(engine):
    Base.metadata.create_all(engine, tables=[NoteFolder.__table__, Note.__table__, NoteVersion.__table__])


def _own(model, oid):
    o = Session.get(model, oid)
    if not o or o.user_id != g.user.id:
        abort(404)
    return o


def _snapshot(note, force=False):
    """Speichert den aktuellen Stand als Version und kappt auf die letzten KEEP_VERSIONS."""
    last = note.versions[0] if note.versions else None
    if not force and last and (_now().replace(tzinfo=None) - last.created_at) < SNAPSHOT_GAP:
        return
    if last and last.title == note.title and last.body == note.body:
        return
    Session.add(NoteVersion(note_id=note.id, title=note.title, body=note.body))
    Session.flush()
    Session.refresh(note, ["versions"])
    for v in note.versions[KEEP_VERSIONS:]:
        Session.delete(v)


@bp.get("/")
@login_required
def index():
    uid = g.user.id
    folders = Session.scalars(select(NoteFolder).where(NoteFolder.user_id == uid).order_by(NoteFolder.name)).all()
    fid = request.args.get("folder", type=int)
    q = (request.args.get("q") or "").strip()
    stmt = select(Note).where(Note.user_id == uid)
    if fid:
        stmt = stmt.where(Note.folder_id == fid)
    if q:
        stmt = stmt.where(Note.title.ilike(f"%{q}%") | Note.body.ilike(f"%{q}%"))
    notes = Session.scalars(stmt.order_by(Note.pinned.desc(), Note.updated_at.desc())).all()
    nid = request.args.get("n", type=int)
    cur = _own(Note, nid) if nid else (notes[0] if notes else None)
    return render_template("notes.html", folders=folders, notes=notes, cur=cur, fid=fid, q=q)


@bp.post("/new")
@login_required
def new():
    fid = request.form.get("folder_id", type=int)
    if fid:
        _own(NoteFolder, fid)
    n = Note(user_id=g.user.id, folder_id=fid or None, title="Neue Notiz")
    Session.add(n)
    Session.commit()
    return redirect(url_for("notes.index", n=n.id, folder=fid or None))


@bp.post("/<int:nid>/save")
@login_required
def save(nid):
    n = _own(Note, nid)
    title = (request.form.get("title") or "").strip()[:200]
    body = (request.form.get("body") or "")[:MAX_BODY]
    if (title, body) != (n.title, n.body):
        _snapshot(n)                      # Stand VOR der Änderung sichern
        n.title, n.body, n.updated_at = title, body, _now()
        Session.commit()
    return jsonify(ok=True, updated=n.updated_at.strftime("%d.%m.%Y %H:%M"))


@bp.post("/<int:nid>/pin")
@login_required
def pin(nid):
    n = _own(Note, nid)
    n.pinned = not n.pinned
    Session.commit()
    return redirect(url_for("notes.index", n=nid))


@bp.post("/<int:nid>/move")
@login_required
def move(nid):
    n = _own(Note, nid)
    fid = request.form.get("folder_id", type=int)
    if fid:
        _own(NoteFolder, fid)
    n.folder_id = fid or None
    Session.commit()
    return redirect(url_for("notes.index", n=nid, folder=fid or None))


@bp.post("/<int:nid>/restore/<int:vid>")
@login_required
def restore(nid, vid):
    n = _own(Note, nid)
    v = Session.get(NoteVersion, vid)
    if not v or v.note_id != n.id:
        abort(404)
    t, b = v.title, v.body
    _snapshot(n, force=True)              # aktueller Stand bleibt wiederherstellbar
    n.title, n.body, n.updated_at = t, b, _now()
    Session.commit()
    return redirect(url_for("notes.index", n=nid))


@bp.post("/<int:nid>/delete")
@login_required
def delete(nid):
    Session.delete(_own(Note, nid))
    Session.commit()
    return redirect(url_for("notes.index"))


@bp.post("/folders/new")
@login_required
def folder_new():
    name = (request.form.get("name") or "").strip()[:80]
    if name:
        Session.add(NoteFolder(user_id=g.user.id, name=name))
        Session.commit()
    return redirect(url_for("notes.index"))


@bp.post("/folders/<int:fid>/rename")
@login_required
def folder_rename(fid):
    f = _own(NoteFolder, fid)
    name = (request.form.get("name") or "").strip()[:80]
    if name:
        f.name = name
        Session.commit()
    return redirect(url_for("notes.index", folder=fid))


@bp.post("/folders/<int:fid>/delete")
@login_required
def folder_delete(fid):
    f = _own(NoteFolder, fid)
    for n in Session.scalars(select(Note).where(Note.folder_id == fid)):
        n.folder_id = None               # Notizen bleiben erhalten
    Session.delete(f)
    Session.commit()
    return redirect(url_for("notes.index"))
