# Roadmap: Kontakt-Statistiken

Branch: `feature/contact-stats`

## Entscheidungen
- Niederlage nur bei ausgelosten Verlosungen mit Teilnahme; laufende = offen.
- Gewinner werden über das Los (`ticket_id`) dem Kontakt zugeordnet, Fallback: Abgleich über `winner_name` (nur wenn das Los gelöscht wurde).
- Verkäufe = Cashflow-Einnahmen mit Kontakt, ohne Tilgungen (`payment_cash_links`). Tilgungen zählen aber zu "Einnahmen gesamt".
- Kombigebühr getrennt: verdient (bezahlter Aufpreis) und aufgelaufen gesamt (inkl. offen).
- Abschlussdatum einer Leihe = letztes Tilgungsdatum bei Status `done` (keine Migration).
- Keine Schemaänderung; alles wird aus vorhandenen Daten berechnet.

## Architektur
- `app/contact_stats.py`: Summen, Ø/Min/Max, Leihen-Kennzahlen (rein, Ganzzahl-Cent).
- `app/contact_loans.py`: Einzelliste und Zeitreihe der Leihen (rein).
- `app/contact_extras.py`: Bestand und Gewinnspiele (rein).
- `app/contact_views.py`: Blueprint `cstats`, Route `/contacts/<id>`; Filter `?zeitraum=all|30|90|month|year` und `?gran=week|month`.
- Vergleichstabelle `/contacts/stats` folgt in Phase 5.
- Tests: `tests/test_contact_stats.py`, `test_contact_loans.py`, `test_contact_extras.py`, `test_contact_views.py`.
- `app/stats.py` bleibt unberührt (veraltete Felder).

## Phasen
1. [x] `contact_stats.py` + Tests
2. [x] Kontakt-Detailseite mit Zeitraumfilter und Template (`contact_detail.html`, Button in `contacts.html`)
3. [x] Leihen-Verlauf je Woche/Monat und Einzelliste (`contact_loans.py`)
4. [x] Bestand (Verkauft/Verliehen/Wareneingang je Artikel) und Gewinnspiele (Teilnahmen, Lose, Siege, Niederlagen, offen) (`contact_extras.py`)
5. [ ] Vergleichstabelle `/contacts/stats` mit Sortierung, README-Update
