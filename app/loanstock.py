"""Leihe aus dem Bestand.

Eine Leihe (Richtung "give") kann optional einen Bestandsartikel und eine Menge in g enthalten. Die Menge wird beim
Speichern vom Bestand abgebucht (Bestandsbuchung "Leihe #ID (verliehen)"). Das EUR-Feld der Leihe ist davon
unabhängig. Bearbeiten der Leihe bucht um (Storno + neue Buchung, nur bei Änderung), Löschen der Leihe bucht zurück.
Tilgungen und Rückgaben berühren den Bestand nicht.

Tabelle entry_stock_links (Leihe <-> Bestandsbuchung) legt ensure_schema() beim Start an.
"""
from sqlalchemy import ForeignKey, Integer, Numeric, select
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base, Session
from .inventory import StockItem, StockMovement, qty
from .models import Entry  # noqa: F401  (Tabelle entries für den ForeignKey)


class EntryStockLink(Base):
    __tablename__ = "entry_stock_links"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    entry_id: Mapped[int] = mapped_column(ForeignKey("entries.id", ondelete="CASCADE"), unique=True, index=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("stock_items.id", ondelete="CASCADE"), index=True)
    delta: Mapped[object] = mapped_column(Numeric(14, 3))  # negativ = vom Bestand abgebucht


def ensure_schema(engine):
    Base.metadata.create_all(engine, tables=[EntryStockLink.__table__])


def link_of(entry_id):
    return Session.scalar(select(EntryStockLink).where(EntryStockLink.entry_id == entry_id))


def info(e):
    """Anzeigeinfos zur Bestandsverrechnung einer Leihe (oder None)."""
    link = link_of(e.id)
    if not link:
        return None
    it = Session.get(StockItem, link.item_id)
    return {"name": it.name if it else "(gelöscht)", "qty": -link.delta, "unit": it.unit if it else "g"}


def check(user_id, item_id, amount, entry_id=None):
    """Prüft eine geplante Abbuchung. Gibt (fehler, warnung) zurück.

    Reicht der Bestand nicht, blockiert der Artikel nur, wenn "Verkauf blockieren" aktiv ist; sonst gibt es eine Warnung.
    """
    it = Session.get(StockItem, item_id)
    if not it or it.user_id != user_id:
        return "Ungültiger Bestandsartikel.", None
    if not amount or amount <= 0:
        return "Die Menge aus dem Bestand muss größer als 0 sein.", None
    avail = it.quantity
    old = link_of(entry_id) if entry_id else None
    if old and old.item_id == it.id:
        avail -= old.delta  # bisherige Abbuchung dieser Leihe würde zurückgebucht
    if amount > avail:
        msg = f"Bestand von {it.name} reicht nicht: {qty(avail)} {it.unit} vorhanden, {qty(amount)} {it.unit} benötigt."
        return (msg, None) if it.block_on_shortage else (None, msg)
    return None, None


def unlink(entry_id):
    """Bucht eine bestehende Abbuchung zurück und entfernt die Verknüpfung."""
    old = link_of(entry_id)
    if not old:
        return
    it = Session.get(StockItem, old.item_id)
    if it:
        it.quantity -= old.delta
        Session.add(StockMovement(item_id=it.id, delta=-old.delta, reason=f"Storno Leihe #{entry_id}"))
    Session.delete(old)
    Session.flush()


def sync(entry, item_id, amount):
    """Stellt die Bestandsabbuchung für die Leihe her (entry.id muss existieren)."""
    old = link_of(entry.id)
    if not item_id or amount is None:
        unlink(entry.id)
        return
    if old and old.item_id == item_id and -old.delta == amount:
        return  # unverändert
    unlink(entry.id)
    it = Session.get(StockItem, item_id)
    delta = -amount
    it.quantity += delta
    Session.add(StockMovement(item_id=it.id, delta=delta, reason=f"Leihe #{entry.id} (verliehen)"))
    Session.add(EntryStockLink(entry_id=entry.id, item_id=it.id, delta=delta))
    Session.flush()
