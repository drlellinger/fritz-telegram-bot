# Sicherheit

[← Zurück zur Übersicht](../README.md)

## Was geschützt ist

- **Anmeldepasswörter** speichert der Bot nur als Hash (scrypt). Nach fünf Fehlversuchen ist die Anmeldung für fünf Minuten gesperrt.
- **Postfach-Passwörter und Bot-Tokens** liegen verschlüsselt in der Datenbank (Volume `daten`). Der Schlüssel liegt getrennt davon im Volume `schluessel`. Das Webinterface zeigt sie nie an.
- **Exportdateien** sind mit dem Passwort des Benutzers verschlüsselt.

## Backup

Sichere beide Volumes, aber **an verschiedenen Orten**: Wer nur die Datenbank hat, kann die Zugangsdaten nicht lesen. Geht der Schlüssel verloren, startet der Bot nicht mehr. Dann `docker compose run --rm fritzbot python -m fritzbot zugangsdaten-verwerfen` ausführen und die Zugangsdaten neu eingeben.

## Grenzen

Der Bot muss sich ohne Zutun anmelden können und braucht dafür den Schlüssel. Gegen jemanden mit vollem Zugriff auf den laufenden Rechner oder dessen Speicherkarte hilft die Verschlüsselung deshalb nicht.

Der Verlauf ist nicht verschlüsselt: Betreffzeilen mit Namen und Rufnummern stehen lesbar in der Datenbank und werden nach 90 Tagen gelöscht.

Gib Konten nur an Personen, denen du vertraust: Beim Testen eines Postfachs baut der Bot eine Verbindung zu dem Server auf, den der Benutzer einträgt, auch im Heimnetz.

Das Webinterface selbst spricht nur HTTP. Wie du es mit HTTPS absicherst, steht unter [Zugriff von außen](installation.md#zugriff-von-außen).
