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
- `app/contact_views.py`: Blueprint `cstats`, Route `/contacts/<id>`; Filter `?zeitraum=all|30|90|month|year` und `?gran=week|month`.
- Vergleichstabelle `/contacts/stats` folgt in Phase 5.
- Tests in `tests/test_contact_stats.py` und `tests/test_contact_views.py`.
- `app/stats.py` bleibt unberührt (veraltete Felder).

## Phasen
1. [x] `contact_stats.py`: Summen, Ø/Min/Max Einnahmen/Ausgaben je Woche/Monat, Gesamt eingenommen/verliehen, Anzahl Verkäufe/Leihen, Kombigebühr (verdient/aufgelaufen) + Tests
2. [x] Kontakt-Detailseite mit Zeitraumfilter und Template (`contact_detail.html`, Button in `contacts.html`)
3. [ ] Leihen-Kennzahlen in der UI verfeinern (Basis steckt bereits in Phase 1/2: Dauer, Überschneidung, Verhältnis)
4. [ ] Bestand (Artikel je Kontakt über `stock_links`) und Gewinnspiele (Teilnahmen, Siege, Niederlagen, offen)
5. [ ] Vergleichstabelle `/contacts/stats` mit Sortierung, README-Update
