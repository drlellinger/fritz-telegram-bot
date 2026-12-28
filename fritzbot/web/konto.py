"""Ersteinrichtung, Anmeldung und Passwort."""

import secrets

from flask import Blueprint, current_app, flash, g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from .kontext import kontext
from .schutz import anmelden

MIN_PASSWORT = 10
MAX_NAME = 40
# Vergleichswert für unbekannte Namen: Die Antwortzeit verrät sonst, welche es gibt.
_KEIN_BENUTZER = generate_password_hash(secrets.token_hex(16))

seiten = Blueprint("konto", __name__)


def neuer_name() -> str | None:
    name = request.form.get("name", "").strip()
    if 1 <= len(name) <= MAX_NAME:
        return name
    flash(f"Der Benutzername braucht 1 bis {MAX_NAME} Zeichen.", "fehler")
    return None


def _passwort_stimmt(passwort_hash: str, feld: str, fehlertext: str) -> bool:
    """Prüft ein eingegebenes Passwort und bremst das Durchprobieren."""
    sperre = kontext().anmeldesperre
    adresse = request.remote_addr or "?"
    if not sperre.versuch_erlaubt(adresse):
        flash("Zu viele Fehlversuche. Bitte in 5 Minuten erneut versuchen.", "fehler")
    elif check_password_hash(passwort_hash, request.form.get(feld, "")):
        sperre.erfolg(adresse)
        return True
    else:
        flash(fehlertext, "fehler")
    return False


def passwort_bestaetigt(feld: str) -> bool:
    """Prüft das Passwort des angemeldeten Benutzers noch einmal."""
    return _passwort_stimmt(g.benutzer.passwort, feld, "Dein Passwort ist falsch.")


def neues_passwort() -> str | None:
    """Prüft das Formular und liefert den Hash, bei Fehlern None."""
    passwort = request.form.get("neu", "")
    if len(passwort) < MIN_PASSWORT:
        flash(f"Das Passwort braucht mindestens {MIN_PASSWORT} Zeichen.", "fehler")
    elif passwort != request.form.get("wiederholung"):
        flash("Die beiden Passwörter stimmen nicht überein.", "fehler")
    else:
        return generate_password_hash(passwort)
    return None


@seiten.get("/gesund")
def gesund():
    return "ok"


# Browser und iOS fragen diese Adressen auch ohne Verweis in der Seite ab.
@seiten.get("/<any('favicon.ico', 'apple-touch-icon.png'):datei>")
def symbol(datei):
    return current_app.send_static_file(datei)


@seiten.route("/einrichten", methods=["GET", "POST"])
def einrichten():
    speicher = kontext().speicher
    if speicher.alle_benutzer():
        return redirect(url_for("empfaenger.uebersicht"))
    if request.method == "POST" and (name := neuer_name()) and (passwort_hash := neues_passwort()):
        if benutzer_id := speicher.ersten_benutzer_anlegen(name, passwort_hash):
            anmelden(benutzer_id, passwort_hash)
        return redirect(url_for("empfaenger.uebersicht"))
    return render_template("einrichten.html", min_passwort=MIN_PASSWORT)


@seiten.route("/login", methods=["GET", "POST"])
def login():
    if g.benutzer:
        return redirect(url_for("empfaenger.uebersicht"))
    if request.method == "POST":
        b = kontext().speicher.benutzer_mit_namen(request.form.get("name", "").strip())
        stimmt = _passwort_stimmt(
            b.passwort if b else _KEIN_BENUTZER, "passwort", "Benutzername oder Passwort ist falsch."
        )
        if b and stimmt:
            anmelden(b.id, b.passwort)
            return redirect(url_for("empfaenger.uebersicht"))
    return render_template("login.html")


@seiten.post("/logout")
def logout():
    session.clear()
    return redirect(url_for("konto.login"))


@seiten.route("/passwort", methods=["GET", "POST"])
def passwort():
    if request.method == "POST" and passwort_bestaetigt("alt") and (passwort_hash := neues_passwort()):
        kontext().speicher.passwort_setzen(g.benutzer.id, passwort_hash)
        anmelden(g.benutzer.id, passwort_hash)
        flash("Passwort geändert. Andere Geräte wurden abgemeldet.", "erfolg")
        return redirect(url_for("empfaenger.uebersicht"))
    return render_template("passwort.html", min_passwort=MIN_PASSWORT)
