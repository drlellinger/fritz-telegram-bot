"""Benutzerverwaltung, nur für Administratoren."""

from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from ..speicher import Benutzer
from .kontext import kontext
from .konto import MIN_PASSWORT, neuer_name, neues_passwort

seiten = Blueprint("benutzer", __name__, url_prefix="/benutzer")


@seiten.before_request
def nur_administratoren():
    if not g.benutzer.admin:
        abort(403, "Das dürfen nur Administratoren.")


def _anderer(benutzer_id: int) -> Benutzer:
    """Das eigene Konto ist ausgenommen, damit immer ein Administrator übrig bleibt."""
    b = kontext().speicher.benutzer(benutzer_id)
    if not b or b.id == g.benutzer.id:
        abort(404)
    return b


@seiten.route("/", methods=["GET", "POST"])
def liste():
    speicher = kontext().speicher
    if request.method == "POST" and (name := neuer_name()) and (passwort_hash := neues_passwort()):
        if speicher.benutzer_anlegen(name, passwort_hash, admin="admin" in request.form):
            flash(f"„{name}“ wurde angelegt.", "erfolg")
            return redirect(url_for("benutzer.liste"))
        flash(f"Den Benutzer „{name}“ gibt es schon.", "fehler")
    konten = [(b, len(speicher.empfaenger(benutzer_id=b.id))) for b in speicher.alle_benutzer()]
    return render_template("benutzer.html", konten=konten, min_passwort=MIN_PASSWORT)


@seiten.route("/<int:benutzer_id>/passwort", methods=["GET", "POST"])
def passwort(benutzer_id):
    b = _anderer(benutzer_id)
    if request.method == "POST" and (passwort_hash := neues_passwort()):
        speicher = kontext().speicher
        # Zuerst die Zugangsdaten: Sonst käme ein Administrator über das neue Passwort an sie heran.
        speicher.zugangsdaten_verwerfen(b.id)
        speicher.verlauf_loeschen(b.id)
        speicher.passwort_setzen(b.id, passwort_hash)
        kontext().dienst.abgleichen()
        flash(f"Neues Passwort für „{b.name}“ gespeichert. Die Empfänger sind pausiert.", "erfolg")
        return redirect(url_for("benutzer.liste"))
    return render_template("benutzer_passwort.html", b=b, min_passwort=MIN_PASSWORT)


@seiten.post("/<int:benutzer_id>/loeschen")
def loeschen(benutzer_id):
    b = _anderer(benutzer_id)
    kontext().speicher.benutzer_loeschen(b.id)
    kontext().dienst.abgleichen()
    flash(f"„{b.name}“ wurde mit allen Empfängern gelöscht.", "erfolg")
    return redirect(url_for("benutzer.liste"))
