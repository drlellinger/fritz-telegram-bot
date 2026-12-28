"""Zugriffsschutz: Anmeldung, CSRF und Sicherheits-Header für alle Seiten."""

import hashlib
import hmac
import secrets

from flask import Response, abort, g, redirect, request, session, url_for

from ..speicher import Benutzer
from .kontext import kontext

OEFFENTLICH = ("static", "konto.gesund", "konto.symbol")
_CSP = (
    "default-src 'none'; style-src 'self'; script-src 'self'; connect-src 'self'; img-src 'self'; "
    "form-action 'self'; frame-ancestors 'none'; base-uri 'none'"
)


def _kennung(passwort_hash: str) -> str:
    # Bindet die Sitzung an das Passwort: Eine Änderung meldet alle anderen ab.
    return hashlib.sha256(passwort_hash.encode()).hexdigest()


def anmelden(benutzer_id: int, passwort_hash: str) -> None:
    session.clear()
    session.permanent = True
    session["benutzer"] = benutzer_id
    session["anmeldung"] = _kennung(passwort_hash)


def _angemeldeter() -> Benutzer | None:
    b = kontext().speicher.benutzer(session.get("benutzer", 0))
    return b if b and hmac.compare_digest(session.get("anmeldung", ""), _kennung(b.passwort)) else None


def csrf_token() -> str:
    if "csrf" not in session:
        session["csrf"] = secrets.token_urlsafe(32)
    return session["csrf"]


def _pruefe_csrf() -> None:
    gesendet = request.form.get("csrf", "")
    if not gesendet or not hmac.compare_digest(gesendet.encode(), session.get("csrf", "").encode()):
        abort(400, "Die Seite ist abgelaufen. Bitte neu laden und erneut versuchen.")


def pruefe_zugriff() -> Response | None:
    """Läuft vor jeder Anfrage. Eine Antwort ersetzt die eigentliche Seite."""
    if request.endpoint in OEFFENTLICH:
        return None
    if request.method == "POST":
        _pruefe_csrf()
    g.benutzer = _angemeldeter()
    if not g.benutzer and not kontext().speicher.alle_benutzer():
        return None if request.endpoint == "konto.einrichten" else redirect(url_for("konto.einrichten"))
    if g.benutzer or request.endpoint == "konto.login":
        return None
    if request.path.startswith("/pruefen/"):
        abort(401, "Bitte neu anmelden.")
    return redirect(url_for("konto.login"))


def setze_kopfzeilen(antwort: Response) -> Response:
    antwort.headers["Content-Security-Policy"] = _CSP
    antwort.headers["X-Content-Type-Options"] = "nosniff"
    antwort.headers["Referrer-Policy"] = "same-origin"
    if request.endpoint != "static":
        antwort.headers["Cache-Control"] = "no-store"
    return antwort
