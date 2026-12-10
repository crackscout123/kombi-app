# Kombi-App v2 – Roadmap

## 1. Inventar / Bestandssystem
- [ ] Formular / Dateninput: Typ (Grün / Braun / Weiß), Einkaufsdatum, Menge (g), Gesamtpreis (€), Name
- [ ] DB-Modell + Migration für Inventar
- [ ] CRUD-Endpunkte + UI
- [ ] Statistiken: monatliche & wöchentliche Ausgaben (€ total, Ø €/kg, Vergleich mit vorherigem Zyklus)

## 2. Cashflow-System
- [ ] Tägliche Cash-Eingänge tracken
- [ ] Formular / Dateninput: Kontakt, Datum (Uhrzeit?), Typ (Grün / Braun / Weiß) / Menge (?), Betrag
- [ ] Statistiken: täglicher / wöchentlicher / monatlicher Cashflow (total / p.P.)
- [ ] Top 1–10 (t / w / m)

## 3. Weiteres
### Analyse & Tracking
- [ ] Umsatz / Gewinn / Ausgaben analysieren & tracken
- [ ] Prognosen, Durchschnitte, Auffälligkeiten etc.

### Max-Kombi-Einstellung
- [ ] Admin: Einstellungen -> Max-Kombi (z. B. 150)
- [ ] Wenn jemand nah dran ist: Name markiert (gelb)
- [ ] Beim Eintragen: Warnmeldung
- [ ] Wenn exceeded: Username rot + Meldung (rot) bei neuem Kombi-Eintrag; Speichern muss doppelt bestätigt werden

### Personenbezogene Kombi-Sperre
- [ ] Zeitliche & permanente Sperre pro Person
- [ ] Wenn aktiv: System blockiert neue Einträge für diese Person

## Offene Fragen
- Cashflow: Uhrzeit zusätzlich zum Datum erfassen?
- Cashflow: Typ / Menge pro Eintrag nötig?
