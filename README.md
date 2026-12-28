# Fritz-Telegram-Bot

Leitet die Push-Mails von FRITZ!Boxen, nebenbei auch von Telekom Speedports, als übersichtliche Nachrichten an Telegram weiter und räumt sie danach aus dem Posteingang.

- Anrufe, Anrufbeantworter (als abspielbare Sprachnachricht), neue Geräte, Portfreigaben, Updates, Internet-Adresse, WLAN-Gastzugang und Berichte
- beliebig viele Empfänger, jeder mit eigenem Postfach und eigenem Telegram-Bot
- mehrere FRITZ!Boxen je Empfänger, mit eigenem Anzeigenamen
- Regeln je Nachrichtentyp und Box: *an*, *stumm* oder *aus*, Mail in den Papierkorb oder im Posteingang lassen
- Berichte wahlweise nur mit Gesamtzahlen oder mit vollständiger Anruf- und Geräteliste, das Ereignisprotokoll auf Wunsch als Textdatei
- Einrichtung im Webinterface, auf Wunsch mit mehreren Benutzern
- Export und Import der Einstellungen

Der Bot braucht keinen Zugriff auf die FRITZ!Box, sondern nur ausgehende Verbindungen zum Postfach (IMAP) und zu Telegram.

## Installation

Voraussetzung ist Docker mit Compose, zum Beispiel auf einem Raspberry Pi ab Modell 3 (32 oder 64 Bit).

```sh
cp .env.example .env
docker compose up -d --build
```

Danach <http://localhost:8080> öffnen und ein Konto anlegen. Soll das Webinterface im ganzen Heimnetz erreichbar sein, in der `.env` `WEB_BIND=0.0.0.0` setzen und den Befehl erneut ausführen. Lege das Konto gleich nach dem ersten Start fest: Bis dahin kann das jeder tun, der die Seite erreicht.

## Einrichtung

1. **FRITZ!Box:** Unter *System > Push Service* die gewünschten Benachrichtigungen an das Postfach senden lassen. Mehrere Boxen brauchen unterschiedliche Absendernamen, damit der Bot sie unterscheiden kann.
2. **Telegram:** Bei [@BotFather](https://t.me/BotFather) mit `/newbot` einen Bot anlegen und ihm eine Nachricht schreiben.
3. **Webinterface:** *Empfänger hinzufügen*, Zugangsdaten eintragen, beide Verbindungen testen und speichern.

Gemeldet werden Mails, die ab dann eintreffen. Jede Box erscheint nach ihrer ersten Mail und kann eigene Regeln bekommen.

Ältere Mails holst du auf der Seite des Empfängers mit *Ganzen Posteingang verarbeiten* nach. Das meldet alle Fritzbox-Mails, die noch im Posteingang liegen, auch schon gemeldete.

## Mehrere Benutzer

Das zuerst angelegte Konto ist Administrator und legt im Menü unter *Benutzer* weitere an. Jeder Benutzer verwaltet seine eigenen Empfänger und sieht die der anderen nicht, auch Administratoren sehen nur ihre eigenen. Wird ein Benutzer gelöscht, verschwinden auch seine Empfänger.

Gib Konten nur an Personen, denen du vertraust: Beim Testen eines Postfachs baut der Bot eine Verbindung zu dem Server auf, den der Benutzer einträgt, auch im Heimnetz. Wer den Rechner verwaltet, kommt technisch immer an alle Zugangsdaten.

Setzt ein Administrator im Webinterface ein fremdes Passwort neu, löscht der Bot die gespeicherten Zugangsdaten und den Verlauf dieses Benutzers und pausiert seine Empfänger. So kann sich niemand auf diesem Weg fremde Zugangsdaten verschaffen.

**Umstieg von der Version mit nur einem Passwort:** Der Benutzername lautet `admin`, das Passwort bleibt gleich. Alle vorhandenen Empfänger gehören diesem Konto.

## Export und Import

Im Menü unter *Import und Export* speichert jeder Benutzer seine Empfänger mit Zugangsdaten, Boxen und Regeln in einer Datei. Der Bot fragt dabei das Passwort ab und verschlüsselt die Datei damit. **Zum Import ist genau dieses Passwort nötig**, auch wenn es inzwischen geändert wurde. Benutzerkonten und Verlauf sind nicht enthalten.

Beim Import werden Empfänger mit demselben Postfach überschrieben, neue kommen hinzu, alle anderen bleiben unverändert. Beim Umzug auf ein anderes Gerät den alten Bot vorher beenden, sonst melden beide.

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
| Passwort vergessen | `docker compose exec fritzbot python -m fritzbot passwort-zuruecksetzen BENUTZER` |

## Sicherheit

- **Anmeldepasswörter** speichert der Bot nur als Hash (scrypt). Nach fünf Fehlversuchen ist die Anmeldung für fünf Minuten gesperrt.
- **Postfach-Passwörter und Bot-Tokens** liegen verschlüsselt in der Datenbank (Volume `daten`). Der Schlüssel liegt getrennt davon im Volume `schluessel`. Das Webinterface zeigt sie nie an.
- **Verlauf:** Betreffzeilen mit Namen und Rufnummern stehen unverschlüsselt in der Datenbank und werden nach 90 Tagen gelöscht.

Sichere beide Volumes, aber **an verschiedenen Orten**: Wer nur die Datenbank hat, kann die Zugangsdaten nicht lesen. Geht der Schlüssel verloren, startet der Bot nicht mehr. Dann `docker compose run --rm fritzbot python -m fritzbot zugangsdaten-verwerfen` ausführen und die Zugangsdaten neu eingeben.

Der Bot muss sich ohne Zutun anmelden können und braucht dafür den Schlüssel. Gegen jemanden mit vollem Zugriff auf den laufenden Rechner oder dessen Speicherkarte hilft die Verschlüsselung deshalb nicht.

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

Ein fertiges Image prüfst du so. Das Skript startet einen eigenen Container und entfernt ihn danach wieder:

```sh
docker build --platform linux/arm64 -t fritzbot-test .
tests/docker.sh fritzbot-test linux/arm64
```

Dieselben Prüfungen laufen bei jedem Push auf `main` und jedem Pull Request über GitHub Actions ([ci.yml](.github/workflows/ci.yml)), das Image dabei für `linux/amd64`, `linux/arm64` und `linux/arm/v7`.

---

Kein Produkt von AVM/FRITZ! oder der Deutschen Telekom. FRITZ!Box und Speedport sind Marken der jeweiligen Inhaber.
