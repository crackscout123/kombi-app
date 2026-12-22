# Roadmap: Kontakt-Statistiken

Branch: `feature/contact-stats`

## Entscheidungen
- Niederlage nur bei ausgelosten Verlosungen mit Teilnahme; laufende = offen.
- Gewinner werden über das Los (`ticket_id`) dem Kontakt zugeordnet, Fallback: Abgleich über `winner_name`.
- Verkäufe = Cashflow-Einnahmen mit Kontakt, ohne Tilgungen (`payment_cash_links`). Tilgungen zählen aber zu "Einnahmen gesamt".
- Kombigebühr getrennt: verdient (bezahlter Aufpreis) und aufgelaufen gesamt (inkl. offen).
- Abschlussdatum einer Leihe = letztes Tilgungsdatum bei Status `done` (keine Migration).
- Keine Schemaänderung; alles wird aus vorhandenen Daten berechnet.

## Architektur
- `app/contact_stats.py`: reine Funktionen ohne DB-Zugriff (wie `engine.py`), Ganzzahl-Cent.
- Routen: `/contacts/<id>` (Detail mit Zeitraumfilter `?periode=week|month|all`) und `/contacts/stats` (Vergleichstabelle).
- Tests in `tests/test_contact_stats.py`.
- `app/stats.py` bleibt unberührt (veraltete Felder).

## Phasen
1. [ ] `contact_stats.py`: Summen, Ø/Min/Max Einnahmen/Ausgaben je Woche/Monat, Gesamt eingenommen/verliehen, Anzahl Verkäufe/Leihen, Kombigebühr (verdient/aufgelaufen) + Tests
2. [ ] Kontakt-Detailseite mit Zeitraumfilter und Template
3. [ ] Leihen-Kennzahlen: Anzahl nehmen/vergeben (€), Ø Dauer bis Schließung, neue Leihen vor Schließung offener, Verhältnis Leihen zu Cashflow-Einnahmen
4. [ ] Bestand (Artikel je Kontakt über `stock_links`) und Gewinnspiele (Teilnahmen, Siege, Niederlagen, offen)
5. [ ] Vergleichstabelle `/contacts/stats` mit Sortierung, README-Update
