"""Verknüpfung Tilgung -> Cashflow.

Eine Geldtilgung (auch die Vollzahlung) einer verliehenen Leihe (Richtung "give") erzeugt automatisch eine
Einnahme im Cashflow. Bearbeiten und Löschen der Tilgung (oder der Leihe) wird nachgezogen.
Nicht erfasst werden: Rückgaben von Geräten (kein Geld), Verbindlichkeiten ("take") und die Auszahlung der Leihe
selbst (sie erscheint nicht als Ausgabe).

Tabelle payment_cash_links (Tilgung <-> Cashflow-Eintrag) legt ensure_schema() beim Start an.
"""
from sqlalchemy import ForeignKey, Integer, select
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base, Session
from .models import CashEntry, Payment


class PaymentCashLink(Base):
    __tablename__ = "payment_cash_links"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    payment_id: Mapped[int] = mapped_column(ForeignKey("payments.id", ondelete="CASCADE"), unique=True, index=True)
    cash_entry_id: Mapped[int] = mapped_column(ForeignKey("cash_entries.id", ondelete="CASCADE"), unique=True, index=True)


def ensure_schema(engine):
    Base.metadata.create_all(engine, tables=[PaymentCashLink.__table__])


def link_of(payment_id):
    return Session.scalar(select(PaymentCashLink).where(PaymentCashLink.payment_id == payment_id))


def source_map(cash_ids):
    """{cash_entry_id: entry_id} für Cashflow-Einträge, die aus einer Tilgung stammen."""
    if not cash_ids:
        return {}
    rows = Session.execute(
        select(PaymentCashLink.cash_entry_id, Payment.entry_id)
        .join(Payment, Payment.id == PaymentCashLink.payment_id)
        .where(PaymentCashLink.cash_entry_id.in_(list(cash_ids)))).all()
    return {c: e for c, e in rows}


def _note(e):
    return (f"Tilgung: {e.title} (Leihe #{e.id})" if e.title else f"Tilgung Leihe #{e.id}")[:200]


def drop(payment_id):
    """Entfernt den verknüpften Cashflow-Eintrag (falls vorhanden)."""
    link = link_of(payment_id)
    if not link:
        return
    ce = Session.get(CashEntry, link.cash_entry_id)
    Session.delete(link)
    Session.flush()
    if ce is not None:
        Session.delete(ce)
        Session.flush()


def sync(p, e):
    """Stellt den Cashflow-Eintrag zur Tilgung p (Leihe e) her. Gibt True zurück, wenn ein Eintrag existiert."""
    wanted = p.kind == "money" and e.direction == "give" and (p.amount_cents or 0) > 0
    if not wanted:
        drop(p.id)
        return False
    link = link_of(p.id)
    ce = Session.get(CashEntry, link.cash_entry_id) if link else None
    if link and ce is None:
        Session.delete(link)
        Session.flush()
        link = None
    if ce is None:
        ce = CashEntry(user_id=e.user_id, direction="in", amount_cents=p.amount_cents, occurred_on=p.paid_on,
                       contact_id=e.contact_id, note=_note(e))
        Session.add(ce)
        Session.flush()
        Session.add(PaymentCashLink(payment_id=p.id, cash_entry_id=ce.id))
    else:
        ce.direction, ce.amount_cents, ce.occurred_on = "in", p.amount_cents, p.paid_on
        ce.contact_id, ce.note = e.contact_id, _note(e)
    Session.flush()
    return True


def sync_entry(e):
    """Nach Änderung der Leihe (Richtung, Kontakt, Titel) alle Tilgungen neu abgleichen."""
    for p in list(e.payments):
        sync(p, e)


def drop_entry(e):
    """Vor dem Löschen der Leihe: alle verknüpften Cashflow-Einträge entfernen."""
    for p in list(e.payments):
        drop(p.id)
