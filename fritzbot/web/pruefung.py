"""Verbindungstests, die app.js aus dem Formular heraus aufruft."""

from functools import wraps
from http import HTTPStatus

from flask import Blueprint, jsonify, request

from ..postfach import fehlertext
from ..speicher import Empfaenger
from ..telegram import Telegram, TelegramFehler
from .formular import lies_empfaenger
from .kontext import kontext

seiten = Blueprint("pruefung", __name__, url_prefix="/pruefen")


class EingabeFehler(Exception):
    """Es fehlt noch eine Angabe im Formular."""


def _telegramfehler(e: TelegramFehler) -> str:
    if e.code in (HTTPStatus.UNAUTHORIZED, HTTPStatus.NOT_FOUND):
        return "Das Bot-Token ist ungültig"
    return str(e)


def _als_json(funktion):
    """Reicht die Formulardaten weiter und verpackt Ergebnis oder Fehler als JSON."""

    @wraps(funktion)
    def ausfuehren():
        empfaenger_id = request.form.get("id", 0, type=int)
        e, fehler = lies_empfaenger(kontext().empfaenger(empfaenger_id) if empfaenger_id else None)
        try:
            return jsonify(ok=True, **funktion(e, fehler))
        except TelegramFehler as f:
            text = _telegramfehler(f)
        except EingabeFehler as f:
            text = str(f)
        except Exception as f:  # noqa: BLE001 - jeder Fehler soll lesbar im Formular erscheinen
            text = fehlertext(f)
        return jsonify(ok=False, text=text)

    return ausfuehren


def _bot(e: Empfaenger) -> Telegram:
    if not e.telegram_token:
        raise EingabeFehler("Bitte zuerst das Bot-Token eintragen")
    return kontext().telegram(e.telegram_token, e.telegram_chat_id)


@seiten.post("/postfach")
@_als_json
def postfach(e, fehler):
    if fehler:
        raise EingabeFehler(" ".join(fehler))
    if not (e.imap_host and e.imap_benutzer and e.imap_passwort):
        raise EingabeFehler("Bitte Server, Benutzername und Passwort eintragen")
    return {"text": f"Verbunden. Papierkorb: {kontext().pruefe_postfach(e)}"}


@seiten.post("/chats")
@_als_json
def chats(e, _fehler):
    with _bot(e) as bot:
        name, gefunden = bot.bot_name(), bot.chats()
    if not gefunden:
        raise EingabeFehler(
            f"Noch kein Chat gefunden. Schreib @{name} in Telegram eine Nachricht und versuche es dann erneut."
        )
    return {"text": "Chat auswählen:", "chats": gefunden}


@seiten.post("/telegram")
@_als_json
def telegram(e, _fehler):
    if not e.telegram_chat_id:
        raise EingabeFehler("Bitte zuerst die Chat-ID eintragen")
    with _bot(e) as bot:
        bot.sende_text("✅ <b>Testnachricht</b>\nDie Verbindung funktioniert.")
    return {"text": "Testnachricht gesendet"}
