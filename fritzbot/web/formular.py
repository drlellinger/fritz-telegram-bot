"""Liest die Zugangsdaten eines Empfängers aus dem abgeschickten Formular."""

from dataclasses import replace

from flask import request

from ..speicher import Empfaenger

STANDARD_PORT = 993
MAX_PORT = 65535
PFLICHT = {
    "name": "Name",
    "imap_host": "IMAP-Server",
    "imap_benutzer": "Benutzername",
    "imap_passwort": "Passwort",
    "telegram_token": "Bot-Token",
    "telegram_chat_id": "Chat-ID",
}


def _port(text: str) -> int | None:
    if not text:
        return STANDARD_PORT
    try:
        port = int(text)
    except ValueError:
        return None
    return port if 1 <= port <= MAX_PORT else None


def _ergaenze_geheimnisse(e: Empfaenger, alt: Empfaenger) -> tuple[Empfaenger, list[str]]:
    """Leere Passwortfelder bedeuten: gespeicherten Wert behalten."""
    if not e.telegram_token:
        e = replace(e, telegram_token=alt.telegram_token)
    if e.imap_passwort:
        return e, []
    # Das gespeicherte Passwort nie an einen anderen Server schicken.
    if (e.imap_host, e.imap_benutzer) != (alt.imap_host, alt.imap_benutzer):
        return e, ["Server oder Benutzername wurde geändert, bitte das Postfach-Passwort neu eingeben."]
    return replace(e, imap_passwort=alt.imap_passwort), []


def lies_empfaenger(alt: Empfaenger | None) -> tuple[Empfaenger, list[str]]:
    """Liefert den Empfänger und eine Liste von Fehlermeldungen."""
    f = {k: v.strip() for k, v in request.form.items() if k != "imap_passwort"}
    fehler = []
    port = _port(f.get("imap_port", ""))
    if port is None:
        port = STANDARD_PORT
        fehler.append(f"Der Port muss eine Zahl zwischen 1 und {MAX_PORT} sein.")
    e = Empfaenger(
        id=alt.id if alt else 0,
        name=f.get("name", ""),
        aktiv="aktiv" in f,
        imap_host=f.get("imap_host", ""),
        imap_port=port,
        imap_starttls=f.get("sicherheit") == "starttls",
        imap_benutzer=f.get("imap_benutzer", ""),
        imap_passwort=request.form.get("imap_passwort", ""),
        papierkorb_ordner=f.get("papierkorb_ordner", ""),
        erlaubte_absender=f.get("erlaubte_absender", ""),
        telegram_token=f.get("telegram_token", ""),
        telegram_chat_id=f.get("telegram_chat_id", ""),
    )
    if alt:
        e, geheimnisfehler = _ergaenze_geheimnisse(e, alt)
        fehler += geheimnisfehler
    return e, fehler


def fehlende_felder(e: Empfaenger, geheimnisse: bool = True) -> list[str]:
    freiwillig = () if geheimnisse else ("imap_passwort", "telegram_token")
    return [f"{titel} fehlt." for feld, titel in PFLICHT.items() if feld not in freiwillig and not getattr(e, feld)]
