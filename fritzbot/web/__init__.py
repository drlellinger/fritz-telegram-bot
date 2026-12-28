"""Webinterface zum Einrichten von Empfängern, Boxen und Regeln."""

import secrets
from datetime import datetime, timedelta
from http import HTTPStatus

from flask import Flask, g, jsonify, render_template, request
from werkzeug.middleware.proxy_fix import ProxyFix

from ..darstellung import TITEL
from ..dienst import Dienst
from ..postfach import pruefe
from ..speicher import Speicher, Status
from ..telegram import Telegram
from . import empfaenger, konto, pruefung, schutz
from .kontext import Kontext

_STATUS = {
    Status.OFFEN: "wartet",
    Status.ZUGESTELLT: "gemeldet, noch nicht verschoben",
    Status.ERLEDIGT: "erledigt",
    Status.VERLOREN: "nicht gemeldet",
}


def _fehlerseite(e):
    if request.path.startswith("/pruefen/"):
        return jsonify(ok=False, text=e.description), e.code
    text = "Diese Seite gibt es nicht." if e.code == HTTPStatus.NOT_FOUND else e.description
    return render_template("fehler.html", text=text), e.code


def _zeit(wert: float | None) -> str:
    return datetime.fromtimestamp(wert).strftime("%d.%m.%Y %H:%M") if wert else "–"


def _vorlagenwerte() -> dict:
    return {
        "csrf_token": schutz.csrf_token,
        "titel_je_typ": TITEL,
        "status_text": _STATUS,
        "angemeldet": g.get("angemeldet", False),
    }


def erstelle_app(
    speicher: Speicher, dienst: Dienst, *, hinter_proxy: bool = False, pruefe_postfach=pruefe, telegram=Telegram
) -> Flask:
    app = Flask(__name__, template_folder="../templates", static_folder="../static")
    app.extensions["fritzbot"] = Kontext(speicher, dienst, pruefe_postfach, telegram)
    speicher.einstellung_anlegen("sitzungsschluessel", secrets.token_hex(32))
    app.config.update(
        SECRET_KEY=speicher.einstellung("sitzungsschluessel"),
        SESSION_COOKIE_NAME="fritzbot",
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=hinter_proxy,
        PERMANENT_SESSION_LIFETIME=timedelta(days=14),
        MAX_CONTENT_LENGTH=256 * 1024,
    )
    if hinter_proxy:
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

    app.before_request(schutz.pruefe_zugriff)
    app.after_request(schutz.setze_kopfzeilen)
    app.context_processor(_vorlagenwerte)
    app.add_template_filter(_zeit, "zeit")
    for code in (HTTPStatus.BAD_REQUEST, HTTPStatus.UNAUTHORIZED, HTTPStatus.NOT_FOUND):
        app.register_error_handler(code, _fehlerseite)
    for modul in (konto, empfaenger, pruefung):
        app.register_blueprint(modul.seiten)
    return app
