# Kontakt-Statistiken

Seiten (Blueprint `cstats`, `app/contact_views.py`):
- `/contacts/<id>`: Statistik eines Kontakts (Button "Statistik" in der Kontaktliste).
- `/contacts/stats`: Vergleichstabelle über alle Kontakte (Button "Vergleich"), Spaltenköpfe sortieren.

Filter: `?zeitraum=all|30|90|month|year`, `?gran=week|month` (nur Detailseite), Vergleich zusätzlich `?sort=<spalte>&dir=asc|desc`.

## Module (alle rein, ohne DB-Zugriff, mit Tests)
| Modul | Inhalt |
|---|---|
| `contact_stats.py` | Summen, Ø/Min/Max je Woche/Monat, Leihen-Kennzahlen, Kombigebühr, Verhältnis Leihen/Einnahmen |
| `contact_loans.py` | Einzelliste der Leihen, Zeitreihe je Woche/Monat |
| `contact_extras.py` | Artikel aus Bestand, Gewinnspiele (Teilnahmen, Siege, Niederlagen) |
| `contact_compare.py` | Zeilen, Sortierung und Summen der Vergleichstabelle |

## Definitionen
- **Verkäufe:** Cashflow-Einnahmen mit Kontakt ohne Tilgungen verliehener Leihen. Tilgungen zählen zu "Eingenommen".
- **Kombigebühr verdient:** bezahlter Aufpreis (Aufpreis gesamt minus offener Aufpreis) der verliehenen Leihen. **Aufgelaufen:** Aufpreis gesamt inkl. offen.
- **Dauer bis Schließung:** Leihdatum bis letztes Tilgungsdatum bei Status "erledigt".
- **Neue Leihe bei offener früherer:** frühere Leihe derselben Richtung mit Leihdatum vor dem Start und Abschluss am/nach dem Start (oder noch offen).
- **Leihen/Einnahme:** genommene Leihen geteilt durch Anzahl aller Cashflow-Einnahmen des Kontakts.
- **Gewinnspiele:** Teilnahme = Verlosung mit mindestens einem Los. Sieg = Gewinn, Niederlage = ausgeloste Verlosung ohne Gewinn, offen = noch nicht ausgelost. Zuordnung über das Los, nur bei gelöschtem Los über den Namen des Gewinners.
- **Zeitraumfilter:** Buchungsdatum (Cashflow), Leihdatum (Leihen), Auslosungsdatum bzw. Anlagedatum (Verlosungen).
- Keine Schemaänderung, alles wird aus vorhandenen Daten berechnet.
