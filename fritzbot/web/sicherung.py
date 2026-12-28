"""Export und Import der Einstellungen des angemeldeten Benutzers als verschlüsselte Datei."""

import json
from datetime import datetime
from enum import StrEnum

from flask import Blueprint, Response, flash, g, redirect, render_template, request, url_for

from ..mail import Berichtsinhalt, Hersteller, Typ
from ..schluessel import SchluesselFehler, mit_passwort_entschluesseln, mit_passwort_verschluesseln
from ..speicher import Empfaenger, Meldung
from .formular import MAX_PORT, fehlende_felder
from .kontext import kontext
from .konto import passwort_bestaetigt

FORMAT = "fritz-telegram-bot"
VERSION = 2
MAX_TEXT = 500

seiten = Blueprint("sicherung", __name__, url_prefix="/sicherung")


class DateiFehler(ValueError):
    """Die Datei ist keine brauchbare Sicherung."""


def _lies(daten, felder: dict) -> dict:
    """Übernimmt nur bekannte Felder und nur Werte der erwarteten Art."""
    if not isinstance(daten, dict):
        raise DateiFehler("Der Aufbau der Datei stimmt nicht.")
    werte = {}
    for name, art in felder.items():
        wert = daten.get(name)
        if isinstance(art, tuple):  # freiwillige Angabe
            if wert is None:
                werte[name] = None
                continue
            art = art[0]  # noqa: PLW2901
        if issubclass(art, StrEnum) and isinstance(wert, str) and wert in list(art):
            werte[name] = art(wert)
        elif type(wert) is art and (art is not str or len(wert) <= MAX_TEXT):
            werte[name] = wert
        else:
            raise DateiFehler(f"Die Angabe „{name}“ fehlt oder ist ungültig.")
    return werte


def _liste(daten: dict, name: str) -> list:
    if not isinstance(daten.get(name), list):
        raise DateiFehler(f"Die Angabe „{name}“ fehlt oder ist ungültig.")
    return daten[name]


_EMPFAENGER = {name: art for name, art in Empfaenger.__annotations__.items() if name != "id"}
_BOX = {"absender": str, "name": str, "anzeigename": str, "modell": (str,), "hersteller": Hersteller}
_REGEL = {"typ": Typ, "meldung": (Meldung,), "papierkorb": (bool,), "bericht": (Berichtsinhalt,), "protokoll": (bool,)}


def _regeln(daten: dict) -> list[dict]:
    return [_lies(r, _REGEL) for r in _liste(daten, "regeln")]


def _empfaenger(daten) -> dict:
    werte = _lies(daten, _EMPFAENGER)
    if fehler := fehlende_felder(Empfaenger(id=0, **werte), geheimnisse=werte["aktiv"]):
        raise DateiFehler(" ".join(fehler))
    if not 1 <= werte["imap_port"] <= MAX_PORT:
        raise DateiFehler("Der Port ist ungültig.")
    boxen = [_lies(b, _BOX) | {"regeln": _regeln(b)} for b in _liste(daten, "boxen")]
    return werte | {"regeln": _regeln(daten), "boxen": boxen}


def lies_datei(roh: bytes, passwort: str) -> list[dict]:
    """Prüft die Datei vollständig, bevor etwas gespeichert wird."""
    try:
        daten = json.loads(roh)
    except (ValueError, RecursionError):
        raise DateiFehler("Das ist keine Exportdatei des Fritz-Telegram-Bots.") from None
    if not isinstance(daten, dict) or daten.get("format") != FORMAT:
        raise DateiFehler("Das ist keine Exportdatei des Fritz-Telegram-Bots.")
    if daten.get("version") != VERSION:
        raise DateiFehler("Die Datei stammt aus einer anderen Version des Bots.")
    try:
        inhalt = json.loads(mit_passwort_entschluesseln(daten, passwort))
    except SchluesselFehler as e:
        raise DateiFehler(str(e)) from None
    if not isinstance(inhalt, list):
        raise DateiFehler("Der Aufbau der Datei stimmt nicht.")
    return [_empfaenger(e) for e in inhalt]


@seiten.get("/")
def seite():
    return render_template("sicherung.html")


@seiten.post("/export")
def exportieren():
    if not passwort_bestaetigt("passwort"):
        return redirect(url_for("sicherung.seite"))
    jetzt = datetime.now().astimezone()
    daten = {
        "format": FORMAT,
        "version": VERSION,
        "erstellt": jetzt.isoformat(timespec="seconds"),
    } | mit_passwort_verschluesseln(
        json.dumps(kontext().speicher.exportieren(g.benutzer.id)).encode(), request.form["passwort"]
    )
    return Response(
        json.dumps(daten, indent=2),
        mimetype="application/json",
        headers={"Content-Disposition": f'attachment; filename="fritz-telegram-bot-{jetzt:%Y-%m-%d}.json"'},
    )


@seiten.post("/import")
def importieren():
    datei = request.files.get("datei")
    try:
        if not datei:
            raise DateiFehler("Bitte eine Datei auswählen.")
        neu, geaendert = kontext().speicher.importieren(
            g.benutzer.id, lies_datei(datei.read(), request.form.get("passwort", ""))
        )
    except DateiFehler as e:
        flash(f"Nichts importiert: {e}", "fehler")
        return redirect(url_for("sicherung.seite"))
    kontext().dienst.abgleichen()
    flash(f"Import abgeschlossen: {neu} Empfänger neu, {geaendert} aktualisiert.", "erfolg")
    return redirect(url_for("empfaenger.uebersicht"))
