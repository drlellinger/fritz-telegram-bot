"""Versand über die Telegram-Bot-API."""

import logging
import shutil
import subprocess
from http import HTTPStatus

import httpx

# httpx protokolliert sonst jede URL, und darin steht das Bot-Token.
logging.getLogger("httpx").setLevel(logging.WARNING)
log = logging.getLogger(__name__)

MAX_BILDUNTERSCHRIFT = 1024


# Meldungen für die Oberfläche. Die Antwort von Telegram selbst steht nur im Protokoll.
_FEHLERTEXTE = {
    None: "Telegram ist nicht erreichbar",
    HTTPStatus.BAD_REQUEST: "Telegram hat die Anfrage abgelehnt, bitte die Chat-ID prüfen",
    HTTPStatus.UNAUTHORIZED: "Das Bot-Token ist ungültig",
    HTTPStatus.FORBIDDEN: "Der Bot darf in diesen Chat nicht schreiben, bitte den Chat mit dem Bot starten",
    HTTPStatus.NOT_FOUND: "Das Bot-Token ist ungültig",
    HTTPStatus.CONFLICT: "Der Bot wird schon von einem anderen Programm abgefragt",
    HTTPStatus.TOO_MANY_REQUESTS: "Zu viele Anfragen an Telegram, bitte später erneut versuchen",
}


class TelegramFehler(Exception):
    def __init__(self, text: str, code: int | None = None, warten: float | None = None):
        super().__init__(text)
        self.code = code
        self.warten = warten

    @property
    def text(self) -> str:
        """Meldung für die Oberfläche, ohne Einzelheiten der Antwort."""
        return _FEHLERTEXTE.get(self.code, "Telegram meldet einen Fehler, Einzelheiten stehen im Protokoll")


def zu_sprachnachricht(wav: bytes) -> bytes | None:
    """Wandelt WAV in OGG/Opus um. Ohne opusenc (opus-tools) oder bei Fehlern: None."""
    opusenc = shutil.which("opusenc")
    if not opusenc:
        return None
    try:
        lauf = subprocess.run(  # noqa: S603 - feste Argumente, die Aufnahme kommt nur über stdin
            [opusenc, "--quiet", "--speech", "--bitrate", "24", "-", "-"],
            input=wav,
            capture_output=True,
            timeout=120,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as e:
        log.warning("Umwandlung der Sprachnachricht fehlgeschlagen: %s", type(e).__name__)
        return None
    if lauf.returncode != 0 or not lauf.stdout:
        log.warning("opusenc: %s", lauf.stderr.decode(errors="replace")[:300])
        return None
    return lauf.stdout


class Telegram:
    def __init__(self, token: str, chat_id: str, basis: str = "https://api.telegram.org"):
        self._url = f"{basis}/bot{token}/"
        self._chat_id = chat_id
        self._http = httpx.Client(timeout=httpx.Timeout(60, connect=15))

    def schliessen(self) -> None:
        self._http.close()

    def __enter__(self):
        return self

    def __exit__(self, *_) -> None:
        self.schliessen()

    def _aufruf(self, methode: str, daten: dict, dateien: dict | None = None):
        try:
            antwort = self._http.post(self._url + methode, data=daten, files=dateien)
        except (httpx.HTTPError, httpx.InvalidURL) as e:
            # Nur den Fehlertyp nennen: Die Meldung kann die URL samt Token enthalten.
            raise TelegramFehler(f"Telegram nicht erreichbar ({type(e).__name__})") from None
        try:
            inhalt = antwort.json()
        except ValueError:
            inhalt = {}
        if not isinstance(inhalt, dict):
            inhalt = {}
        if inhalt.get("ok"):
            return inhalt.get("result")
        raise TelegramFehler(
            f"Telegram {antwort.status_code}: {inhalt.get('description', 'unerwartete Antwort')}",
            code=antwort.status_code,
            warten=(inhalt.get("parameters") or {}).get("retry_after"),
        )

    def bot_name(self) -> str:
        return self._aufruf("getMe", {}).get("username", "?")

    def chats(self) -> list[dict[str, str]]:
        """Chats, aus denen der Bot zuletzt Nachrichten bekommen hat."""
        gefunden = {}
        for neuigkeit in self._aufruf("getUpdates", {"timeout": 0}):
            for inhalt in neuigkeit.values():
                chat = inhalt.get("chat") if isinstance(inhalt, dict) else None
                if chat:
                    name = (
                        chat.get("title")
                        or " ".join(filter(None, (chat.get("first_name"), chat.get("last_name"))))
                        or chat.get("username")
                    )
                    gefunden[str(chat["id"])] = name or "Unbenannt"
        return [{"id": i, "name": n} for i, n in gefunden.items()]

    def sende_text(self, html: str, stumm: bool = False) -> None:
        self._aufruf(
            "sendMessage",
            {
                "chat_id": self._chat_id,
                "text": html,
                "parse_mode": "HTML",
                "disable_notification": "true" if stumm else "false",
                "link_preview_options": '{"is_disabled": true}',
            },
        )

    def sende_aufnahme(self, html: str, wav: bytes, dateiname: str, stumm: bool = False) -> None:
        """Schickt die Aufnahme als Sprachnachricht, notfalls als WAV-Datei."""
        daten = {
            "chat_id": self._chat_id,
            "caption": html,
            "parse_mode": "HTML",
            "disable_notification": "true" if stumm else "false",
        }
        if ogg := zu_sprachnachricht(wav):
            try:
                self._aufruf("sendVoice", daten, {"voice": ("nachricht.ogg", ogg, "audio/ogg")})
                return
            except TelegramFehler as e:
                # 400 u. a., wenn der Empfänger Sprachnachrichten in Telegram sperrt.
                if e.code != HTTPStatus.BAD_REQUEST:
                    raise
                log.warning("Sprachnachricht abgelehnt, sende Datei: %s", e)
        self.sende_datei(html, wav, dateiname, "audio/x-wav", stumm)

    def sende_datei(self, html: str, inhalt: bytes, dateiname: str, mime_typ: str, stumm: bool = False) -> None:
        self._aufruf(
            "sendDocument",
            {
                "chat_id": self._chat_id,
                "caption": html,
                "parse_mode": "HTML",
                "disable_notification": "true" if stumm else "false",
            },
            {"document": (dateiname, inhalt, mime_typ)},
        )
