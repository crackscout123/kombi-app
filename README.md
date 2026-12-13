# Kombi – Schulden- und Verleih-Tracker mit dynamischem Verzugsausgleich

Multi-User-Web-App mit RBAC, Admin-Panel und Kombi-Engine (fixer Wochenaufpreis, Deckel, Teilzahlungen, Geräteückgaben).
Dazu persönlicher Cashflow, ein eigenständiges Inventar (Bestand in g) mit optionaler Cashflow-Verknüpfung und ein Audit-Log
(„Protokoll“). Oberfläche komplett Deutsch (1.234,56 €, TT.MM.JJJJ, Europe/Berlin).

## Stack
| Schicht | Technik |
|---|---|
| Web | Python 3.12, Flask 3 (serverseitig gerenderte Jinja-Templates, kein Build-Schritt), Gunicorn |
| DB | PostgreSQL 16 über SQLAlchemy 2 (Tests: SQLite) |
| Auth | Argon2id (argon2-cffi), signierte Session-Cookies (HttpOnly, SameSite=Lax, Secure) |
| Mail | smtplib; SMTP-Passwort in der DB per Fernet verschlüsselt |
| Betrieb | Multi-Stage-Dockerfile (Nutzer UID 10001), `docker-compose.yml` (lokal), `stack.yml` (Swarm/Portainer), Image auf `ghcr.io/crackscout123/kombi-app:latest` |

## Funktionen
- **Leihen:** Forderungen und Verbindlichkeiten mit Kontakt, Leihdatum, optionalem Fälligkeitsdatum, Wochenaufpreis, Deckel, Teilzahlungen und (für ältere Einträge) Geräte-Rückgaben. Neue Leihen werden immer als Kategorie „Geld“ angelegt; das Leihdatum ist mit dem heutigen Datum vorbelegt.
- **Kontakte:** pro Nutzer, mit optionaler Kombi-Sperre (zeitlich oder dauerhaft).
- **Cashflow:** persönliche Einnahmen und Ausgaben, optional mit Kontakt, Menge (g) und Notiz.
- **Inventar:** Artikel mit Bestand, Mindestbestand, Bestandsbuchungen und Korrekturen. Mengen sind immer in Gramm (bis drei Nachkommastellen).
- **Cashflow ↔ Inventar (optional):** Eine Einnahme mit gewähltem Artikel bucht die Menge vom Bestand ab, eine Ausgabe bucht sie nur zu, wenn „Menge zum Bestand addieren“ gesetzt ist. Pro Artikel lässt sich „Verkauf blockieren, wenn der Bestand nicht reicht“ aktivieren; ohne Haken wird gespeichert, es erscheint eine Warnung und der Bestand darf negativ werden. Bearbeiten und Löschen eines Cashflow-Eintrags storniert die alte Buchung und bucht ggf. neu.
- **Protokoll (Audit-Log):** Jedes Anlegen, Ändern und Löschen wird mit Zeit, Benutzer, Objekt, alten/neuen Werten, IP, Browser und Pfad festgehalten (Seite `/audit`). Admins sehen alles, normale Nutzer nur Einträge zu ihren eigenen Daten.
- **Admin-Panel:** Nutzerverwaltung, Konfiguration, E-Mail, Statistik, Support-Zugriff per Code.

## Ordnerstruktur
```
app/engine.py        Kombi-Engine (reine Funktionen, Ganzzahl-Cent)
app/models.py        Datenmodell      app/migrations.py  versionierte Migrationen (Auto-Start)
app/security.py      Argon2, CSRF, RBAC-Decorators, DB-Rate-Limit
app/auth.py          Login, Registrierung (optional), Reset, Einladung
app/main.py          Dashboard, Einträge, Tilgung, Kontakte, Einstellungen, Support-Code
app/v2.py            Cashflow, Kombi-Sperre pro Kontakt
app/inventory.py     Inventar/Bestand (eigenes Modul, eigene Tabellen) und Cashflow-Anbindung
app/audit.py         Audit-Log (automatische Erfassung per SQLAlchemy-Events, Seite /audit)
app/admin.py         Nutzer, Konfiguration, E-Mail, Statistik, Support-Zugriff
app/templates, app/static
tests/               test_engine.py (Abschnitt 7), test_tenancy.py (Mandantentrennung, Support)
.github/workflows/docker.yml   CI: baut das Image und pusht es nach ghcr.io
Dockerfile, docker-compose.yml, stack.yml, .env.example
```

## Datenmodell (Kurzform)
`users` · `contacts` (je Nutzer, ohne Verknüpfung zu Konten, mit optionaler Kombi-Sperre) · `entries` (Richtung, Kategorie, Kontakt,
Leihdatum, optionales Fälligkeitsdatum, Hauptschuld in Cent, Stückzahl, Wochensatz, Deckel-Art/-Wert, Ausschluss-Flag) ·
`week_overrides` · `payments` (Geldzahlung oder Rückgabe, Verrechnungsreihenfolge) · `cash_entries` (Einnahme/Ausgabe, Betrag, Menge,
Datum, Notiz, optionaler Kontakt) · `stock_items` · `stock_movements` · `stock_links` (Cashflow-Eintrag ↔ Bestandsbuchung) ·
`audit_log` · `settings` · `tokens` (Einladung/Reset, nur Hash) · `support_grants` · `support_log` · `rate_limits`.
Der Saldo wird **nie gespeichert**, sondern bei jeder Anfrage berechnet.

## Annahmen
1. Stack-Wahl Flask + PostgreSQL + Jinja; Live-Vorschau per kleinem Vanilla-JS, das den Server-Endpunkt `/entries/preview` nutzt (eine Rechenlogik).
2. Geldzahlungen werden chronologisch gegen den **heute** aufgelaufenen Aufpreis und die aktuelle Hauptschuld verrechnet. Die Reihenfolge beeinflusst nur die Aufteilung, nie den Saldo. Änderungen wirken rückwirkend.
3. Geräte/Objekte und Cashflow: Mengen in „g“ können bis zu drei Nachkommastellen enthalten. Hauptschuld-Reduktion bei Rückgabe = Gesamtwert × zurückgegebene Menge ÷ Gesamtmenge (ganzzahlig, kumulativ gerundet, damit die letzte Rückgabe exakt aufgeht). Geräte können zusätzlich per Geld getilgt werden.
4. Wochen-Deckel: Wochen nach dem Deckel zählen nicht. Überschreibungen für Wochen jenseits der angerechneten Wochen werden ignoriert. Betrags-Deckel begrenzt die Summe inkl. Überschreibungen.
5. Leihdatum in der Zukunft → 0 angerechnete Wochen. Zahlungsdaten dürfen nicht in der Zukunft liegen.
6. Dashboard-Summen enthalten alle Einträge; das Ausschluss-Flag wirkt nur auf den Kontakt-Gesamtsaldo.
7. Admins sind zugleich normale Nutzer mit eigenen Daten, sehen aber fremde Daten nur über den Support-Code. Fremde IDs liefern 404 (keine Existenz-Preisgabe).
8. Statistik: „Verleihungen gesamt“ = Summe aller Hauptschulden (beide Richtungen, Geräte mit Wiederbeschaffungswert); „Rückzahlungen“ = Geldzahlungen + Wert zurückgegebener Geräte; „Aktive Nutzer“ = nicht gesperrt und mit gesetztem Passwort.
9. Support-Code: 6 Ziffern, 24 h gültig, nur als HMAC-artiger SHA-256-Hash (mit SECRET_KEY und Nutzer-ID) gespeichert, einmal einlösbar. Rate-Limit: 5 Fehlversuche/15 min je Admin und 10/h je Ziel. Die Sitzung endet bei Widerruf, Ablauf oder „Sitzung beenden“. Der Nutzer sieht im Protokoll Zeit, Ereignis, Admin und IP.
10. Kontakte lassen sich nur löschen, wenn keine Einträge mehr existieren.
11. Passwort-Mindestlänge 10 Zeichen. Passwortänderung/Sperre/Reset beendet alle bestehenden Sitzungen.
12. Einladungslinks werden nie im Admin-Panel angezeigt (sonst könnte der Admin das Konto übernehmen); schlägt der Mailversand fehl, kann die Einladung erneut gesendet werden.
13. Der SMTP-Schlüssel wird aus `SECRET_KEY` abgeleitet – ein Wechsel des Session-Keys macht ein in der DB gespeichertes SMTP-Passwort unlesbar (dann neu eintragen oder `SMTP_PASSWORD` nutzen).
14. Migration `0001_baseline` legt das Schema an; spätere Änderungen als neue, idempotente Migration in `app/migrations.py` ergänzen (aktuell bis `0007_entry_due_date`). Die Tabellen des Inventars und des Audit-Logs legen `inventory.ensure_schema()` und `audit.ensure_schema()` beim Start selbst an.
15. Fälligkeitsdatum: optional, rein informativ. Es beeinflusst weder Ko noch Deckel noch Saldo, darf nicht vor dem Leihdatum liegen und löst in der Detailansicht den Hinweis „überfällig“ aus, solange die Leihe nicht erledigt ist.
16. Neue Leihen haben fest die Kategorie „Geld“. Das Kategoriesystem bleibt bestehen, die Auswahl gibt es nur beim Bearbeiten, damit ältere Geräte-/Objekt-Einträge weiter funktionieren.
17. Inventar: Menge immer in Gramm, keine Umrechnung und keine anderen Einheiten. Die Cashflow-Menge (`pieces`) wird 1:1 in Gramm gebucht. Die Verknüpfung steht in `stock_links` (gebuchte Änderung je Cashflow-Eintrag), damit Bearbeiten und Löschen sauber storniert. SKU und Lagerort gibt es nicht mehr; eventuell vorhandene alte Spalten bleiben ungenutzt in der DB.
18. Audit-Log: Erfasst werden Leihen, Tilgungen, Kontakte, Cashflow, Inventar-Artikel, Bestandsbuchungen, Cashflow-Bestandsverknüpfungen, Benutzer und Einstellungen. Der Eintrag entsteht in derselben Datenbank-Transaktion wie die Änderung (Rollback = kein Eintrag). Passwort-Hashes werden nie gespeichert, Logins (`last_login_at`, `session_version`) bleiben bewusst unprotokolliert. Es gibt keine Route zum Ändern oder Löschen von Einträgen.

## Einschränkungen
- Keine Ende-zu-Ende-Verschlüsselung (nicht gefordert); Mandantentrennung erfolgt per Zugriffskontrolle.
- Die Admin-Statistik berechnet in Python über alle Einträge – für private Größenordnungen ausreichend, nicht für Millionen Zeilen.
- Hinter Swarm-Ingress (`mode: ingress`) sieht die App oft nur die Ingress-IP; für echte Client-IPs im Rate-Limit/Protokoll den Reverse Proxy im selben Overlay-Netz betreiben (Traefik-Beispiel in `stack.yml`).
- Kein Export/Import, keine Mehrsprachigkeit, kein 2FA.
- Audit-Log: Logins/Logouts und Wochensatz-Überschreibungen werden nicht einzeln protokolliert; Folgeänderungen durch Datenbank-Fremdschlüssel (z. B. `contact_id` wird beim Löschen eines Kontakts im Cashflow auf leer gesetzt) ebenfalls nicht. Das Log wächst unbegrenzt und wird nicht automatisch bereinigt.
- Inventar: Mengen nur in Gramm, keine Umrechnung zwischen Einheiten.

## Konfiguration (Umgebungsvariablen; jeweils auch als `NAME_FILE` für Docker Secrets)
| Variable | Bedeutung | Standard |
|---|---|---|
| `SECRET_KEY` | Session-Signatur (min. 16 Zeichen) – **Secret** | – (Pflicht) |
| `DB_HOST`/`DB_PORT`/`DB_NAME`/`DB_USER` | Datenbank | `db`/`5432`/`kombi`/`kombi` |
| `DB_PASSWORD` | DB-Passwort – **Secret** | – |
| `DATABASE_URL` | Alternative zu den DB_*-Werten | – |
| `ADMIN_USERNAME`, `ADMIN_EMAIL`, `ADMIN_PASSWORD` | Erster Admin (nur wenn noch keiner existiert) – Passwort als **Secret** | `admin` |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_FROM`, `SMTP_PASSWORD` | Mail-Fallback; im Admin-Panel überschreibbar | – |
| `APP_NAME`, `BASE_URL` | Name und öffentliche URL für Mail-Links | `Kombi` |
| `COOKIE_SECURE` | Cookie-Flag `Secure` | `true` |
| `TRUST_PROXY` | `X-Forwarded-*` auswerten (ProxyFix) | `true` |
| `PORT` | Port im Container (veröffentlichter Port: `APP_PORT` in der Stack-Datei) | `8000` |
| `SEED_DEMO` | Beispieldaten (Nutzer `demo`, Passwort `DEMO_PASSWORD`) | `false` (compose: `true`) |
| `DB_RETRIES`, `DB_RETRY_DELAY` | Warten auf die DB | `60`, `2` s |
| `APP_IMAGE` | Image für `stack.yml` | `ghcr.io/crackscout123/kombi-app:latest` |

## Deployment

### 1. Lokal
```bash
docker compose up --build
# http://localhost:8000   Admin: admin / admin-local-pass   Demo: demo / demo-passwort-123
```
Ohne eigenen Build lässt sich auch das fertige Image verwenden: `docker compose pull && docker compose up`.

### 2. Image (GitHub Container Registry)
Das Image wird bei jedem Push auf `main` per GitHub Actions (`.github/workflows/docker.yml`) gebaut und als `ghcr.io/crackscout123/kombi-app:latest` veröffentlicht (linux/amd64 und linux/arm64). Zusätzlich entstehen Tags mit dem Commit-Hash (`sha-<hash>`) und, bei Git-Tags wie `v1.0.0`, mit dem Tag-Namen. Das Paket ist öffentlich, zum Herunterladen ist kein Login nötig:
```bash
docker pull ghcr.io/crackscout123/kombi-app:latest
```
Manuell bauen und pushen (optional; Token mit `write:packages` nötig):
```bash
echo $CR_PAT | docker login ghcr.io -u crackscout123 --password-stdin
docker build -t ghcr.io/crackscout123/kombi-app:latest .
docker push ghcr.io/crackscout123/kombi-app:latest
```

### 3. Stack in Portainer
1. Secrets anlegen (Portainer → Secrets → Add secret, oder per CLI auf einem Manager):
   ```bash
   openssl rand -base64 48 | docker secret create kombi_secret_key -
   openssl rand -base64 32 | docker secret create kombi_db_password -
   printf '%s' 'EIN-STARKES-ADMIN-PASSWORT' | docker secret create kombi_admin_password -
   printf '%s' 'smtp-passwort-oder-platzhalter' | docker secret create kombi_smtp_password -
   ```
2. Stacks → Add stack → Web editor → Inhalt von `stack.yml` einfügen. Das Image `ghcr.io/crackscout123/kombi-app:latest` ist als Standard eingetragen, `APP_IMAGE` muss nicht gesetzt werden.
3. Unter *Environment variables* mindestens `ADMIN_EMAIL`, `BASE_URL` und `DB_PLACEMENT` (z. B. `node.hostname == mein-knoten`) eintragen (siehe `.env.example`). Deploy.
4. Die Datenbank ist per `placement.constraints` an einen Knoten gebunden, weil das Volume `db_data` lokal liegt. Für Betrieb ohne feste Bindung ein Netzwerk-Volume (NFS) oder einen externen Postgres nutzen (`DB_HOST`/`DATABASE_URL`).
5. Update auf eine neue Version: Im Stack „Update the stack“ mit aktivierter Option „Re-pull image and redeploy“ ausführen, weil der Tag `latest` bleibt. Neue Migrationen und Tabellen (z. B. `audit_log`) legt die App beim Start selbst an.

### 4. Admin, Proxy, Backup
- **Erster Admin:** entsteht beim ersten Start aus `ADMIN_USERNAME`/`ADMIN_EMAIL`/Secret `kombi_admin_password`. Danach anmelden, Passwort in den Einstellungen ändern, SMTP unter *Admin → E-Mail* eintragen und Testmail senden.
- **Reverse Proxy:** Weiterleitung auf Port `APP_PORT` (oder Traefik-Labels aus `stack.yml`). Der Proxy muss `X-Forwarded-Proto`, `-Host`, `-For` setzen. Prüfen: `https://<domain>/health` → `{"status":"ok"}`, Login funktioniert (Cookie ist `Secure`). Für korrekte IPs im Protokoll muss `X-Forwarded-For` gesetzt sein.
- **Backup (täglich per Cron auf dem DB-Knoten):**
  ```bash
  docker exec $(docker ps -q -f name=<STACKNAME>_db) pg_dump -U kombi kombi | gzip > kombi_$(date +%F).sql.gz
  ```
  Wiederherstellung: `gunzip -c kombi_DATUM.sql.gz | docker exec -i $(docker ps -q -f name=<STACKNAME>_db) psql -U kombi kombi`.
  Alternativ das Volume sichern: `docker run --rm -v <STACKNAME>_db_data:/v -v $PWD:/b alpine tar czf /b/db_data.tgz -C /v .` (DB vorher stoppen).

## Tests
```bash
pip install -r requirements-dev.txt
pytest -q
```
`tests/test_engine.py` deckt alle acht Rechenbeispiele aus Abschnitt 7 ab, `tests/test_tenancy.py` Mandantentrennung, Admin-Isolation, CSRF und den kompletten Support-Code-Ablauf (Einmaligkeit, Ablauf, Widerruf, Rate-Limit).
