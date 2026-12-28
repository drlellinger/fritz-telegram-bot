<div align="center">

<img src="fritzbot/static/apple-touch-icon.png" alt="" width="128" height="128">

# Fritz-Telegram-Bot

**Deine FRITZ!Box meldet sich jetzt in Telegram.**

Anrufe, Sprachnachrichten, neue Geräte, Portfreigaben: alles Wichtige direkt aufs Handy.<br>
Und dein Posteingang bleibt leer.

[![CI](https://github.com/drlellinger/fritz-telegram-bot/actions/workflows/ci.yml/badge.svg)](https://github.com/drlellinger/fritz-telegram-bot/actions/workflows/ci.yml)

[Schnellstart](#in-wenigen-minuten-startklar) · [Bedienung](docs/bedienung.md) · [Sicherheit](docs/sicherheit.md)

</div>

> [!IMPORTANT]
> **Inoffizielles Projekt.** FRITZ!, FRITZ!Box und FRITZ!OS sind Marken der FRITZ! GmbH (vormals AVM). Alle Rechte daran liegen beim Hersteller. Dieses Projekt steht in keiner Verbindung zu ihm. [Mehr dazu](#marken-und-rechte)

## Schluss mit überquellenden Push-Mails

Deine FRITZ!Box weiß viel und erzählt es dir gern, leider per E-Mail. Der Fritz-Telegram-Bot macht daraus kurze, übersichtliche Nachrichten:

<table>
<tr>
<td valign="top">
🏠 <b>Wohnhaus</b> · 7590<br>📞 <b>Anruf</b><br><br><b>Max Muster</b> · <code>03023125014</code><br>🕑 28.12.2026 17:12 Uhr<br><br>#Wohnhaus
</td>
<td valign="top">
🏠 <b>Wohnhaus</b> · 7590<br>🖥 <b>Neue Geräte im Heimnetz</b><br><br>Neu verbunden:<br>• <b>Tablet</b> (WLAN)<br><code>192.168.178.42</code> · <code>02:00:00:12:34:56</code><br><br>#Wohnhaus
</td>
<td valign="top">
🏠 <b>Ferienhaus</b> · 7590<br>⚠️ <b>Neue Portfreigaben</b><br><br>Aus dem Internet erreichbar:<br>• TCP <code>443</code> → nas, Port 443<br><br>Bitte prüfen, ob das beabsichtigt war.<br><br>#Ferienhaus
</td>
</tr>
</table>

Sobald Telegram die Nachricht angenommen hat, räumt der Bot die Mail in den Papierkorb. Oder er lässt sie liegen, ganz wie du willst.

## Das kann er

- 📼 **Anrufbeantworter zum Antippen:** Aufnahmen kommen als abspielbare Sprachnachricht.
- 🏠 **Mehrere Boxen, volle Übersicht:** Zuhause, Büro und Ferienhaus bekommen eigene Namen.
- 🔕 **Nur, was dich interessiert:** Für jede Nachrichtenart und jede Box wählst du *an*, *stumm* oder *aus*.
- 📈 **Berichte auf einen Blick:** kompakt mit Gesamtzahlen oder ausführlich mit Anruf- und Geräteliste.
- 👨‍👩‍👧 **Für die ganze Familie:** Jeder Benutzer hat seinen eigenen Bereich, und jeder Empfänger sein eigenes Postfach und seinen eigenen Bot.
- 🔐 **Zugangsdaten verschlüsselt:** Postfach-Passwörter und Bot-Tokens liegen nie im Klartext in der Datenbank.
- 📦 **Umzug leicht gemacht:** Einstellungen verschlüsselt exportieren und woanders importieren.

Und das Beste: **Der Bot braucht keinen Zugang zu deiner FRITZ!Box.** Er liest nur die Mails, die sie ohnehin verschickt, und läuft bei dir zu Hause.

Du hast einen Speedport der Telekom? Auch dessen Mails [versteht der Bot](docs/bedienung.md#welche-mails-werden-angefasst).

## Alles im Browser eingestellt

<p align="center">
  <img src="docs/bilder/uebersicht.png" alt="Übersicht mit zwei Empfängern, beide verbunden" width="49%">
  <img src="docs/bilder/regeln.png" alt="Regeln je Nachrichtenart mit Auswahl für Telegram und Mail" width="49%">
</p>

## In wenigen Minuten startklar

Du brauchst nur Docker mit Compose:

```sh
git clone https://github.com/drlellinger/fritz-telegram-bot.git
cd fritz-telegram-bot
cp .env.example .env#
# .env bearbeiten
docker compose up -d --build
```

Dann <http://localhost:8080> öffnen, Konto anlegen und den ersten Empfänger hinzufügen. Die [Installationsanleitung](docs/installation.md) führt dich durch jeden Schritt.

## Dokumentation

| | |
|---|---|
| [Installation und Betrieb](docs/installation.md) | Einrichten, Zugriff von außen, Aktualisieren, Umzug |
| [Bedienung](docs/bedienung.md) | Regeln, Benutzer, Export und Import, erkannte Mails |
| [Sicherheit](docs/sicherheit.md) | Was geschützt ist, Backups, Grenzen |
| [Entwicklung](docs/entwicklung.md) | Tests, Code-Prüfungen, Images |

## Marken und Rechte

**FRITZ!, FRITZ!Box und FRITZ!OS sind Marken der FRITZ! GmbH, Berlin (vormals AVM).** Sämtliche Rechte an diesen Marken, Namen und Logos liegen ausschließlich beim Hersteller.

- Dieses Projekt ist **kein Produkt der FRITZ! GmbH**. Es wird von ihr weder hergestellt noch unterstützt, geprüft oder empfohlen.
- Die Marken werden hier nur genannt, um zu beschreiben, mit welchen Geräten der Bot zusammenarbeitet. Ansprüche daran werden nicht erhoben.
- Das Symbol dieses Projekts ist kein Logo der FRITZ! GmbH.
- Die Lizenz dieses Projekts gilt nur für den Quellcode. **Sie räumt keinerlei Rechte an fremden Marken ein.**
- Bei Fragen zum Bot wende dich bitte an [dieses Projekt](https://github.com/drlellinger/fritz-telegram-bot/issues), nicht an den Support des Herstellers.

Speedport ist eine Marke der Deutschen Telekom AG, Telegram eine Marke der Telegram FZ-LLC. Auch zu diesen Unternehmen besteht keine Verbindung.

## Transparenzhinweise

Diese Software wurde mithilfe künstlicher Intelligenz entwickelt.