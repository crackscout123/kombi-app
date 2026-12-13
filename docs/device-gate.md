# Geräte-Freigabe (WebAuthn)

Optionales Gate: Ist es aktiv, erreichen nur vom Admin freigegebene Geräte die App. Kein VPN, keine App, keine DNS-Änderung.

## Ablauf
1. Unbekanntes Gerät öffnet die App und landet auf `/device/`.
2. Es registriert einen geräte-gebundenen Passkey (Plattform-Authenticator) und steht auf *Wartet*.
3. Admin gibt es unter **Admin → Geräte** frei.
4. Das Gerät signiert eine Challenge (`/device/auth/*`) und erhält ein signiertes Geräte-Cookie (`kombi_device`, Standard 7 Tage). Der Gerätestatus wird bei jeder Anfrage in der DB geprüft, Sperren wirken sofort.

## Aktivieren (ohne Aussperren)
1. Als Admin einloggen, **Admin → Geräte**, *Dieses Gerät registrieren und freigeben*.
2. Gate aktivieren. Das geht nur, wenn das aktuelle Gerät freigegeben ist.

## Konfiguration
- `WEBAUTHN_RP_ID` – optional, Standard: Hostname aus `BASE_URL`. `BASE_URL` muss exakt die öffentliche https-URL sein.
- `DEVICE_COOKIE_DAYS` – Gültigkeit des Cookies (Standard 7).
- `DEVICE_GATE_DISABLE=true` – Notausschalter, falls du dich ausgesperrt hast. Danach Container neu starten.
- Neue Variablen müssen in `stack.yml` an den Service durchgereicht werden.

## Grenzen
- `/health` bleibt offen (Healthchecks).
- Plattform-Passkeys können über iCloud/Google synchronisiert werden; das Gate bindet damit an den Passkey, nicht streng an ein Gerät.
- Das Geräte-Cookie ist ein Bearer-Token: Wird es gestohlen, gilt es bis zum Ablauf oder bis der Admin das Gerät sperrt.
