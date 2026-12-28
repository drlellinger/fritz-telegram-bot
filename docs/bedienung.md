# Bedienung

[← Zurück zur Übersicht](../README.md)

## Regeln

Für jede Art von Nachricht legst du fest,

- ob sie in Telegram ankommt: *an*, *stumm* (ohne Ton) oder *aus*,
- ob die Mail danach in den Papierkorb kommt oder im Posteingang bleibt.

Regeln gelten für alle Boxen eines Empfängers oder nur für eine bestimmte. Berichte gibt es wahlweise nur mit Gesamtzahlen oder mit vollständiger Anruf- und Geräteliste, das Ereignisprotokoll auf Wunsch als Textdatei.

## Ältere Mails nachholen

Auf der Seite des Empfängers meldet *Ganzen Posteingang verarbeiten* alle Router-Mails, die noch im Posteingang liegen, auch schon gemeldete.

## Welche Mails werden angefasst?

**FRITZ!Box:** nur Mails mit der typischen Message-ID einer FRITZ!Box (`….mmailer…@fritz.box`). Alles andere bleibt unberührt und ungelesen. Diese Kennung lässt sich fälschen. Wer das ausschließen möchte, trägt unter *Erlaubte Absender* die Adressen seiner Boxen ein. Auch Absender sind fälschbar, solange der Mailanbieter sie nicht prüft.

**Speedport** (getestet mit Mails eines Smart 4R): Diese Router verschicken keine eigene Kennung. Der Bot erkennt sie am Absendernamen, der mit „Speedport“ beginnt, und am festen Hinweistext der Mail. Unterstützt sind verpasste Anrufe, Anmeldungen, VPN-Sitzungen und Firmware-Meldungen.

In den Papierkorb kommt eine Mail erst, wenn Telegram sie angenommen hat. Bei Fehlern versucht der Bot es erneut.

## Mehrere Benutzer

Das zuerst angelegte Konto ist Administrator und legt im Menü unter *Benutzer* weitere an. Jeder Benutzer verwaltet seine eigenen Empfänger und sieht die der anderen nicht, auch Administratoren sehen nur ihre eigenen. Wird ein Benutzer gelöscht, verschwinden auch seine Empfänger.

Setzt ein Administrator im Webinterface ein fremdes Passwort neu, löscht der Bot die gespeicherten Zugangsdaten und den Verlauf dieses Benutzers und pausiert seine Empfänger. So kann sich niemand auf diesem Weg fremde Zugangsdaten verschaffen. Die Regeln bleiben erhalten.

## Export und Import

Im Menü unter *Import und Export* speichert jeder Benutzer seine Empfänger mit Zugangsdaten, Boxen und Regeln in einer Datei. Der Bot fragt dabei das Passwort ab und verschlüsselt die Datei damit. **Zum Import ist genau dieses Passwort nötig**, auch wenn es inzwischen geändert wurde. Benutzerkonten und Verlauf sind nicht enthalten.

Beim Import werden Empfänger mit demselben Postfach überschrieben, neue kommen hinzu, alle anderen bleiben unverändert.
