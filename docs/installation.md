# Installation und Betrieb

[← Zurück zur Übersicht](../README.md)

## Voraussetzungen

- ein Rechner mit Docker und Compose, zum Beispiel ein Raspberry Pi ab Modell 3 (32 oder 64 Bit), ein NAS oder ein Server
- ein Postfach mit IMAP-Zugang, an das deine FRITZ!Box ihre Push-Mails schickt
- ein Telegram-Konto

## Starten

```sh
git clone https://github.com/drlellinger/fritz-telegram-bot.git
cd fritz-telegram-bot
cp .env.example .env
docker compose up -d --build
```

Danach <http://localhost:8080> öffnen und ein Konto anlegen. **Mach das gleich nach dem ersten Start:** Bis dahin kann es jeder tun, der die Seite erreicht.

Soll das Webinterface im ganzen Heimnetz erreichbar sein, setze in der `.env` `WEB_BIND=0.0.0.0` und führe `docker compose up -d` erneut aus. Alle Einstellungen der `.env` sind in [.env.example](../.env.example) erklärt.

## Einrichten

1. **FRITZ!Box:** Unter *System > Push Service* die gewünschten Benachrichtigungen an das Postfach senden lassen. Mehrere Boxen brauchen unterschiedliche Absendernamen, damit der Bot sie unterscheiden kann.
2. **Telegram:** Bei [@BotFather](https://t.me/BotFather) mit `/newbot` einen Bot anlegen und ihm eine Nachricht schreiben.
3. **Webinterface:** *Empfänger hinzufügen*, Zugangsdaten eintragen, beide Verbindungen testen und speichern.

Gemeldet werden Mails, die ab dann eintreffen. Jede Box erscheint nach ihrer ersten Mail und kann eigene Regeln bekommen. Wie es weitergeht, steht in der [Bedienung](bedienung.md).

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
| Beenden | `docker compose down` |
| Passwort vergessen | `docker compose exec fritzbot python -m fritzbot passwort-zuruecksetzen BENUTZER` |

`docker compose down -v` löscht dagegen auch alle Daten.

**Umstieg von der Version mit nur einem Passwort:** Der Benutzername lautet `admin`, das Passwort bleibt gleich. Alle vorhandenen Empfänger gehören diesem Konto.

## Umzug auf ein anderes Gerät

1. Auf der alten Instanz die Einstellungen [exportieren](bedienung.md#export-und-import).
2. Die alte Instanz mit `docker compose down` beenden, sonst melden beide.
3. Auf der neuen Instanz ein Konto anlegen und die Datei importieren. Dabei das Passwort eingeben, mit dem sie exportiert wurde.

Jeder Benutzer exportiert und importiert selbst. Mails, die während des Umzugs eintrafen, holst du mit *Ganzen Posteingang verarbeiten* nach.
