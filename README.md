# Fritz-Telegram-Bot

Leitet die Push-Mails von FRITZ!Boxen, nebenbei auch von Telekom Speedports, als übersichtliche Nachrichten an Telegram weiter und räumt sie danach aus dem Posteingang.

- Anrufe, Anrufbeantworter (als abspielbare Sprachnachricht), neue Geräte, Portfreigaben, Updates, Internet-Adresse, WLAN-Gastzugang und Berichte
- beliebig viele Empfänger, jeder mit eigenem Postfach und eigenem Telegram-Bot
- mehrere FRITZ!Boxen je Empfänger, mit eigenem Anzeigenamen
- Regeln je Nachrichtentyp und Box: *an*, *stumm* oder *aus*, Mail in den Papierkorb oder im Posteingang lassen
- Berichte wahlweise nur mit Gesamtzahlen oder mit vollständiger Anruf- und Geräteliste, das Ereignisprotokoll auf Wunsch als Textdatei
- Einrichtung im Webinterface

Der Bot braucht keinen Zugriff auf die FRITZ!Box, sondern nur ausgehende Verbindungen zum Postfach (IMAP) und zu Telegram.

## Installation

Voraussetzung ist Docker mit Compose, zum Beispiel auf einem Raspberry Pi ab Modell 3 (32 oder 64 Bit).

```sh
cp .env.example .env
docker compose up -d --build
```

Danach <http://localhost:8080> öffnen und ein Passwort festlegen. Soll das Webinterface im ganzen Heimnetz erreichbar sein, in der `.env` `WEB_BIND=0.0.0.0` setzen und den Befehl erneut ausführen. Lege das Passwort gleich nach dem ersten Start fest: Bis dahin kann das jeder tun, der die Seite erreicht.

## Einrichtung

1. **FRITZ!Box:** Unter *System > Push Service* die gewünschten Benachrichtigungen an das Postfach senden lassen. Mehrere Boxen brauchen unterschiedliche Absendernamen, damit der Bot sie unterscheiden kann.
2. **Telegram:** Bei [@BotFather](https://t.me/BotFather) mit `/newbot` einen Bot anlegen und ihm eine Nachricht schreiben.
3. **Webinterface:** *Empfänger hinzufügen*, Zugangsdaten eintragen, beide Verbindungen testen und speichern.

Gemeldet werden Mails, die ab dann eintreffen. Jede Box erscheint nach ihrer ersten Mail und kann eigene Regeln bekommen.

Ältere Mails holst du auf der Seite des Empfängers mit *Ganzen Posteingang verarbeiten* nach. Das meldet alle Fritzbox-Mails, die noch im Posteingang liegen, auch schon gemeldete.

## Welche Mails werden angefasst?

Nur Mails mit der typischen Message-ID einer FRITZ!Box (`….mmailer…@fritz.box`). Alles andere bleibt unberührt und ungelesen. Diese Kennung lässt sich fälschen. Wer das ausschließen möchte, trägt unter *Erlaubte Absender* die Adressen seiner Boxen ein. Auch Absender sind fälschbar, solange der Mailanbieter sie nicht prüft.

In den Papierkorb kommt eine Mail erst, wenn Telegram sie angenommen hat. Bei Fehlern versucht der Bot es erneut.

**Speedports** (getestet mit Mails eines Smart 4R) verschicken keine eigene Kennung. Der Bot erkennt sie am Absendernamen, der mit „Speedport“ beginnt, und am festen Hinweistext der Mail. Unterstützt sind verpasste Anrufe, Anmeldungen, VPN-Sitzungen und Firmware-Meldungen.

## Zugriff von außen

Das Webinterface spricht nur HTTP. Außerhalb des Heimnetzes gehört ein Reverse Proxy mit HTTPS davor (z. B. Caddy, Traefik oder nginx), oder du nutzt ein VPN. Mit Proxy in der `.env` setzen:

```sh
WEB_BIND=127.0.0.1
REVERSE_PROXY=ja
```

Der Proxy muss `X-Forwarded-For`, `X-Forwarded-Proto` und `X-Forwarded-Host` setzen. Caddy macht das von selbst:

```
bot.example.com {
    reverse_proxy 127.0.0.1:8080
}
```

Mit `REVERSE_PROXY=ja` darf der Port nicht auch direkt erreichbar sein, sonst lässt sich die Anmeldesperre umgehen.

## Betrieb

| Aufgabe | Befehl |
|---|---|
| Protokoll ansehen | `docker compose logs -f` |
| Aktualisieren | `git pull && docker compose up -d --build` |
| Passwort vergessen | `docker compose exec fritzbot python -m fritzbot passwort-zuruecksetzen` |

Einstellungen und Verlauf liegen im Docker-Volume `daten`. **Die Datenbank enthält Postfach-Passwörter und Bot-Tokens im Klartext**, weil der Bot sie zum Anmelden braucht. Schütze Backups entsprechend.

## Entwicklung

```sh
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m unittest
.venv/bin/ruff check && .venv/bin/ruff format --check   # Fehlerquellen, Komplexität, Sicherheit, Stil
.venv/bin/vulture                                       # toter Code
.venv/bin/djlint fritzbot/templates --lint              # HTML-Vorlagen
.venv/bin/python -m fritzbot.vorschau mail.eml   # zeigt die Telegram-Nachricht zu einer Mail
```

Dieselben Prüfungen laufen bei jedem Push und Pull Request über GitHub Actions ([ci.yml](.github/workflows/ci.yml)).

---

Kein Produkt von AVM/FRITZ! oder der Deutschen Telekom. FRITZ!Box und Speedport sind Marken der jeweiligen Inhaber.
