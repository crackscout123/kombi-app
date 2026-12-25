"""Einfaches, versioniertes Migrationssystem (laufen beim Start automatisch).

Neue Schemaänderungen: neue Funktion `m000X_...` schreiben und unten in MIGRATIONS eintragen
(idempotentes SQL, z. B. ALTER TABLE ... ADD COLUMN IF NOT EXISTS). Migration 0001 ist die Baseline.
"""
import logging

from sqlalchemy import inspect, text

from .db import Base
from . import models  # noqa: F401  (registriert Tabellen)

log = logging.getLogger("kombi.migrations")
LOCK_ID = 727274


def m0001_baseline(conn):
    Base.metadata.create_all(conn)


def m0002_v2(conn):
    """v2: Cashflow (neue Tabelle) und Kombi-Sperre pro Kontakt (neue Spalten)."""
    Base.metadata.create_all(conn)  # legt nur fehlende Tabellen an
    cols = {c["name"] for c in inspect(conn).get_columns("contacts")}
    false = "FALSE" if conn.dialect.name == "postgresql" else "0"
    if "lock_until" not in cols:
        conn.execute(text("ALTER TABLE contacts ADD COLUMN lock_until DATE"))
    if "lock_permanent" not in cols:
        conn.execute(text(f"ALTER TABLE contacts ADD COLUMN lock_permanent BOOLEAN NOT NULL DEFAULT {false}"))


def m0003_cashflow_personal(conn):
    """Persönlicher Cashflow (Einnahme/Ausgabe, ohne Kontakt); Inventar entfällt."""
    tables = set(inspect(conn).get_table_names())
    if "inventory_items" in tables:
        conn.execute(text("DROP TABLE inventory_items"))
    if "cash_entries" in tables:
        cols = {c["name"] for c in inspect(conn).get_columns("cash_entries")}
        if "direction" not in cols:
            conn.execute(text("DROP TABLE cash_entries"))
    Base.metadata.create_all(conn)


def m0004_cash_contact(conn):
    """Cashflow: optionaler Kontakt und Menge pro Eintrag."""
    cols = {c["name"] for c in inspect(conn).get_columns("cash_entries")}
    if "contact_id" not in cols:
        conn.execute(text("ALTER TABLE cash_entries ADD COLUMN contact_id INTEGER REFERENCES contacts(id)"))
    if "pieces" not in cols:
        conn.execute(text("ALTER TABLE cash_entries ADD COLUMN pieces DECIMAL(100,2)"))


def m0005_fractional_quantities(conn):
    """Speichert Menge und Rückgaben in Tausendsteln statt ganzen Einheiten."""
    conn.execute(text("UPDATE entries SET quantity = quantity * 1000 WHERE quantity IS NOT NULL"))
    conn.execute(text("UPDATE payments SET units = units * 1000"))


def m0006_cashflow_fractional_pieces(conn):
    """Speichert Cashflow-Mengen in Tausendsteln."""
    conn.execute(text("UPDATE cash_entries SET pieces = pieces * 1000 WHERE pieces IS NOT NULL"))


def m0007_entry_due_date(conn):
    """Leihgaben: optionales Fälligkeitsdatum (rein informativ, kein Einfluss auf Saldo/Deckel)."""
    cols = {c["name"] for c in inspect(conn).get_columns("entries")}
    if "due_date" not in cols:
        conn.execute(text("ALTER TABLE entries ADD COLUMN due_date DATE"))


def m0008_alerts(conn):
    """Zeitlich begrenzte und dauerhafte Benutzer-Alerts mit Bedingungen."""
    Base.metadata.create_all(conn)


def m0009_alert_levels(conn):
    """Farb- und Bedeutungsstufen für Alerts."""
    cols = {c["name"] for c in inspect(conn).get_columns("alerts")}
    if "level" not in cols:
        conn.execute(text("ALTER TABLE alerts ADD COLUMN level VARCHAR(10) NOT NULL DEFAULT 'info'"))


MIGRATIONS = [("0001_baseline", m0001_baseline), ("0002_v2", m0002_v2),
              ("0003_cashflow_personal", m0003_cashflow_personal),
              ("0004_cash_contact", m0004_cash_contact),
              ("0005_fractional_quantities", m0005_fractional_quantities),
              ("0006_cashflow_fractional_pieces", m0006_cashflow_fractional_pieces),
              ("0007_entry_due_date", m0007_entry_due_date),
              ("0008_alerts", m0008_alerts),
              ("0009_alert_levels", m0009_alert_levels)]


def run(engine):
    lock_conn = None
    if engine.dialect.name == "postgresql":  # mehrere Replikas starten sicher nacheinander
        lock_conn = engine.connect()
        lock_conn.execute(text("SELECT pg_advisory_lock(:i)"), {"i": LOCK_ID})
    try:
        with engine.begin() as conn:
            conn.execute(text("CREATE TABLE IF NOT EXISTS schema_migrations "
                              "(version VARCHAR(64) PRIMARY KEY, applied_at TIMESTAMP)"))
            done = {r[0] for r in conn.execute(text("SELECT version FROM schema_migrations"))}
            for version, fn in MIGRATIONS:
                if version in done:
                    continue
                log.info("Migration %s", version)
                fn(conn)
                conn.execute(text("INSERT INTO schema_migrations(version, applied_at) VALUES (:v, CURRENT_TIMESTAMP)"),
                             {"v": version})
    finally:
        if lock_conn is not None:
            lock_conn.execute(text("SELECT pg_advisory_unlock(:i)"), {"i": LOCK_ID})
            lock_conn.commit()
            lock_conn.close()
