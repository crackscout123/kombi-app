# Roadmap: Kontakt-Statistiken

Branch: `feature/contact-stats`

Dokumentation der Seiten und Definitionen: `docs/contact-stats.md`.

## Entscheidungen
- Niederlage nur bei ausgelosten Verlosungen mit Teilnahme; laufende = offen.
- Gewinner werden über das Los (`ticket_id`) dem Kontakt zugeordnet, Fallback: Abgleich über `winner_name` (nur wenn das Los gelöscht wurde).
- Verkäufe = Cashflow-Einnahmen mit Kontakt, ohne Tilgungen (`payment_cash_links`). Tilgungen zählen aber zu "Einnahmen gesamt".
- Kombigebühr getrennt: verdient (bezahlter Aufpreis) und aufgelaufen gesamt (inkl. offen).
- Abschlussdatum einer Leihe = letztes Tilgungsdatum bei Status `done` (keine Migration).
- Keine Schemaänderung; alles wird aus vorhandenen Daten berechnet.

## Phasen
1. [x] `contact_stats.py` + Tests
2. [x] Kontakt-Detailseite mit Zeitraumfilter und Template (`contact_detail.html`, Button in `contacts.html`)
3. [x] Leihen-Verlauf je Woche/Monat und Einzelliste (`contact_loans.py`)
4. [x] Bestand und Gewinnspiele (`contact_extras.py`)
5. [x] Vergleichstabelle `/contacts/stats` mit Sortierung (`contact_compare.py`), Doku in `docs/contact-stats.md`

## Offen
- README-Verweis auf `docs/contact-stats.md` (README wurde nicht angefasst).
- Pull Request nach `main` und Test mit echten Daten.
