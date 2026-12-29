"""IMAP-Zugriff auf das Postfach eines Empfängers."""

import errno
import logging
import socket
import ssl
import time
from collections.abc import Callable
from dataclasses import dataclass

from imapclient import IMAPClient, SocketTimeout
from imapclient.exceptions import IMAPClientError, LoginError
from imapclient.imapclient import TRASH

from .mail import Hersteller, hersteller_aus_kopf
from .speicher import Empfaenger
from .telegram import TelegramFehler

log = logging.getLogger(__name__)

# Ergänzt die englischen Namen, die IMAPClient selbst kennt.
_PAPIERKORB_NAMEN = ("papierkorb", "gelöschte elemente", "gelöschte objekte", "gelöscht", "trash")
_BLOCK = 200


class PostfachFehler(Exception):
    """Der Text ist für die Oberfläche bestimmt."""

    def __init__(self, text: str):
        super().__init__(text)
        self.text = text


@dataclass(frozen=True)
class Kopf:
    uid: int
    hersteller: Hersteller | None  # nur Vorauswahl, siehe mail.erkenne
    absender: str


def verbinde(e: Empfaenger) -> IMAPClient:
    kontext = ssl.create_default_context()
    client = IMAPClient(
        e.imap_host,
        port=e.imap_port,
        ssl=not e.imap_starttls,
        ssl_context=None if e.imap_starttls else kontext,
        timeout=SocketTimeout(connect=20, read=60),
    )
    if e.imap_starttls:
        client.starttls(kontext)
    client.login(e.imap_benutzer, e.imap_passwort)
    return client


class Postfach:
    def __init__(self, client: IMAPClient, papierkorb: str = ""):
        self._client = client
        self._papierkorb = papierkorb
        info = client.select_folder("INBOX")
        self.uidvalidity = int(info[b"UIDVALIDITY"])
        self.uidnext = int(info.get(b"UIDNEXT") or max(client.search(["ALL"]), default=0) + 1)
        self.kann_warten = client.has_capability("IDLE")

    def schliessen(self) -> None:
        try:
            self._client.logout()
        except (IMAPClientError, OSError):
            self._client.shutdown()

    def neue_koepfe(self, ab_uid: int):
        """Liefert blockweise die Köpfe aller Mails mit einer UID größer als ab_uid."""
        # Manche Server zeigen neue Mails einer offenen Sitzung erst nach einem Befehl.
        self._client.noop()
        # "n:*" liefert immer mindestens die letzte Mail, auch wenn ihre UID kleiner ist.
        uids = sorted(u for u in self._client.search(["UID", f"{ab_uid + 1}:*"]) if u > ab_uid)
        for i in range(0, len(uids), _BLOCK):
            block = uids[i : i + _BLOCK]
            antwort = self._client.fetch(block, ["ENVELOPE"])
            koepfe = []
            for uid in block:
                umschlag = antwort.get(uid, {}).get(b"ENVELOPE")
                if umschlag is None:
                    continue
                kennung = (umschlag.message_id or b"").decode("ascii", "replace")
                von = umschlag.from_[0] if umschlag.from_ else None
                teile = (von.mailbox or b"", von.host or b"") if von else (b"", b"")
                name = (von.name or b"").decode("ascii", "replace") if von else ""
                koepfe.append(
                    Kopf(uid, hersteller_aus_kopf(kennung, name), b"@".join(teile).decode("ascii", "replace"))
                )
            yield block[-1], koepfe

    def lade(self, uid: int) -> bytes | None:
        """Holt die ganze Mail, ohne sie als gelesen zu markieren."""
        return self._client.fetch([uid], ["BODY.PEEK[]"]).get(uid, {}).get(b"BODY[]")

    def papierkorb(self) -> str:
        if not self._papierkorb:
            self._papierkorb = self._suche_papierkorb()
        return self._papierkorb

    def _suche_papierkorb(self) -> str:
        ordner = self._client.list_folders()
        for flags, _, name in ordner:
            if TRASH.lower() in {f.lower() for f in flags}:
                return name
        for _, trenner, name in ordner:
            letzter = name.split(trenner.decode())[-1] if trenner else name
            if letzter.lower() in _PAPIERKORB_NAMEN:
                return name
        gefunden = self._client.find_special_folder(TRASH)
        if not gefunden:
            raise PostfachFehler("Kein Papierkorb gefunden, bitte den Ordner in den Einstellungen angeben")
        return gefunden

    def in_papierkorb(self, uid: int) -> None:
        ziel = self.papierkorb()
        if self._client.has_capability("MOVE"):
            self._client.move([uid], ziel)
            return
        self._client.copy([uid], ziel)
        self._client.delete_messages([uid], silent=True)
        # Ohne UIDPLUS nur markieren: EXPUNGE würde auch fremde Mails endgültig löschen.
        if self._client.has_capability("UIDPLUS"):
            self._client.uid_expunge([uid])

    def warte(self, sekunden: float, abbruch: Callable[[], bool]) -> None:
        """Wartet auf neue Mails, höchstens die angegebene Zeit oder bis abbruch() wahr ist."""
        if not self.kann_warten:
            ende = time.monotonic() + min(sekunden, 60)
            while time.monotonic() < ende and not abbruch():
                time.sleep(1)
            return
        self._client.idle()
        try:
            rest = sekunden
            while rest > 0 and not abbruch():
                schritt = min(rest, 2)
                meldungen = self._client.idle_check(timeout=schritt)
                if any(isinstance(m, tuple) and len(m) > 1 and m[1] == b"EXISTS" for m in meldungen):
                    return
                rest -= schritt
        finally:
            self._client.idle_done()


def pruefe(e: Empfaenger, verbinden=verbinde) -> str:
    """Testet Anmeldung und Papierkorb. Liefert den Namen des Papierkorbs."""
    client = verbinden(e)
    postfach = None
    try:
        postfach = Postfach(client, e.papierkorb_ordner)
        ordner = [name for _, _, name in client.list_folders()]
        try:
            papierkorb = postfach.papierkorb()
        except PostfachFehler:
            papierkorb = ""
        if papierkorb not in ordner:
            raise PostfachFehler(f"Papierkorb nicht gefunden. Vorhandene Ordner: {', '.join(ordner)}")
        return papierkorb
    finally:
        postfach.schliessen() if postfach else client.shutdown()


# Reihenfolge zählt: Spezielle Fehler stehen vor ihren Oberklassen.
_FEHLERTEXTE = (
    (LoginError, "Anmeldung abgelehnt, bitte Benutzername und Passwort prüfen"),
    (socket.gaierror, "Servername nicht gefunden"),
    ((ssl.SSLEOFError, ConnectionResetError), "Der Server hat die Verbindung beendet"),
    (TimeoutError, "Zeitüberschreitung, bitte Server und Port prüfen"),
    (ConnectionRefusedError, "Verbindung abgelehnt, bitte Server und Port prüfen"),
    (ssl.SSLCertVerificationError, "Das Zertifikat des Servers ist ungültig, bitte den Servernamen prüfen"),
    (ssl.SSLError, "Verschlüsselung fehlgeschlagen, bitte Port und STARTTLS prüfen"),
)


def fehlertext(e: Exception) -> str:
    """Verständliche Meldung für die Oberfläche. Technische Einzelheiten landen nur im Protokoll."""
    if isinstance(e, PostfachFehler):
        return e.text
    log.warning("Fehlerursache: %r", e)
    if isinstance(e, TelegramFehler):
        return e.text
    if isinstance(e, OSError) and e.errno in (errno.ENETUNREACH, errno.EHOSTUNREACH):
        return "Keine Netzwerkverbindung zum Server"
    return next(
        (text for art, text in _FEHLERTEXTE if isinstance(e, art)),
        "Unerwarteter Fehler, Einzelheiten stehen im Protokoll",
    )
