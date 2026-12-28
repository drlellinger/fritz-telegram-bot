"""Ersteinrichtung, Anmeldung und Passwort."""

from flask import Blueprint, current_app, flash, g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from .kontext import kontext
from .schutz import anmelden

MIN_PASSWORT = 10

seiten = Blueprint("konto", __name__)


def _neues_passwort() -> str | None:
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
    if speicher.einstellung("passwort"):
        return redirect(url_for("empfaenger.uebersicht"))
    if request.method == "POST" and (passwort_hash := _neues_passwort()):
        if speicher.einstellung_anlegen("passwort", passwort_hash):
            anmelden(passwort_hash)
        return redirect(url_for("empfaenger.uebersicht"))
    return render_template("einrichten.html", min_passwort=MIN_PASSWORT)


@seiten.route("/login", methods=["GET", "POST"])
def login():
    if g.angemeldet:
        return redirect(url_for("empfaenger.uebersicht"))
    if request.method == "POST":
        sperre = kontext().anmeldesperre
        adresse = request.remote_addr or "?"
        passwort_hash = kontext().speicher.einstellung("passwort")
        if not sperre.versuch_erlaubt(adresse):
            flash("Zu viele Fehlversuche. Bitte in 5 Minuten erneut versuchen.", "fehler")
        elif check_password_hash(passwort_hash, request.form.get("passwort", "")):
            sperre.erfolg(adresse)
            anmelden(passwort_hash)
            return redirect(url_for("empfaenger.uebersicht"))
        else:
            flash("Das Passwort ist falsch.", "fehler")
    return render_template("login.html")


@seiten.post("/logout")
def logout():
    session.clear()
    return redirect(url_for("konto.login"))


@seiten.route("/passwort", methods=["GET", "POST"])
def passwort():
    if request.method == "POST":
        speicher = kontext().speicher
        if not check_password_hash(speicher.einstellung("passwort"), request.form.get("alt", "")):
            flash("Das bisherige Passwort ist falsch.", "fehler")
        elif passwort_hash := _neues_passwort():
            speicher.einstellung_setzen("passwort", passwort_hash)
            anmelden(passwort_hash)
            flash("Passwort geändert. Andere Geräte wurden abgemeldet.", "erfolg")
            return redirect(url_for("empfaenger.uebersicht"))
    return render_template("passwort.html", min_passwort=MIN_PASSWORT)
