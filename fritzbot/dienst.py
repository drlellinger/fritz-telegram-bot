"""Ein Thread je Empfänger: Postfach überwachen, melden, aufräumen."""

import logging
import threading
import time
from http import HTTPStatus

from imapclient.exceptions import IMAPClientError

from .darstellung import ereignisprotokoll, formatiere_alle
from .mail import Typ, erkenne, lese_nachricht, parse
from .postfach import Postfach, PostfachFehler, fehlertext, verbinde
from .speicher import Auftrag, Empfaenger, Meldung, Speicher, Status
from .telegram import MAX_BILDUNTERSCHRIFT, Telegram, TelegramFehler

log = logging.getLogger(__name__)

# Regelmäßig neu ansetzen: Manche Server und Router trennen ruhende Verbindungen nach 150 Sekunden.
WARTEZEIT = 100
# Ab dieser Dauer galt eine Verbindung als stabil, ein Abbruch wird dann sofort behoben.
STABIL_AB = 60
MAX_PAUSE = 3600
# Telegram erlaubt je Chat dauerhaft etwa eine Nachricht pro Sekunde.
SENDEABSTAND = 1.1


def _verbindungspause(fehlschlaege: int, verbunden: float) -> tuple[float, int]:
    """Liefert die Wartezeit bis zum nächsten Versuch und die neue Zahl der Fehlschläge."""
    if verbunden >= STABIL_AB:
        return 5, 0
    return min(_pause(fehlschlaege), 900), fehlschlaege + 1


def _pause(versuche: int) -> float:
    return min(30 * 2 ** min(versuche, 10), MAX_PAUSE)


class Waechter(threading.Thread):
    def __init__(self, speicher: Speicher, empfaenger: Empfaenger, *, verbinden=verbinde, telegram=None):
        super().__init__(name=f"empfaenger-{empfaenger.id}", daemon=True)
        self.empfaenger = empfaenger
        self.zustand = "startet"
        self.fehler: str | None = None
        self._speicher = speicher
        self._verbinden = verbinden
        self._telegram = telegram or Telegram(empfaenger.telegram_token, empfaenger.telegram_chat_id)
        self._stopp = threading.Event()
        self._nachholen = threading.Event()
        self._zuletzt_gesendet = 0.0
        self._verbunden_seit: float | None = None

    def stoppen(self) -> None:
        self._stopp.set()

    def nachholen(self) -> None:
        """Alle Fritzbox-Mails im Posteingang melden, auch alte und schon gemeldete."""
        self._nachholen.set()

    def run(self) -> None:
        fehlschlaege = 0
        try:
            while not self._stopp.is_set():
                self._verbunden_seit = None
                try:
                    self._sitzung()
                except Exception as e:  # noqa: BLE001 - der Wächter muss jeden Fehler überstehen
                    seit = self._verbunden_seit
                    verbunden = time.monotonic() - seit if seit is not None else 0
                    pause, fehlschlaege = _verbindungspause(fehlschlaege, verbunden)
                    self.zustand, self.fehler = "getrennt", fehlertext(e)
                    log.warning("%s: %s, neuer Versuch in %.0f s", self.empfaenger.name, self.fehler, pause)
                    self._stopp.wait(pause)
        finally:
            self.zustand = "gestoppt"
            self._telegram.schliessen()

    def _sitzung(self) -> None:
        postfach = Postfach(self._verbinden(self.empfaenger), self.empfaenger.papierkorb_ordner)
        try:
            self._stand_pruefen(postfach)
            self.zustand, self.fehler = "verbunden", None
            self._verbunden_seit = time.monotonic()
            log.info("%s: Postfach verbunden", self.empfaenger.name)
            while not self._stopp.is_set():
                while self.durchlauf(postfach) and not self._stopp.is_set():
                    pass  # Währenddessen können weitere Mails eingetroffen sein.
                postfach.warte(self._wartezeit(), lambda: self._stopp.is_set() or self._nachholen.is_set())
        finally:
            postfach.schliessen()

    def _wartezeit(self) -> float:
        naechster = self._speicher.naechster_versuch(self.empfaenger.id)
        if naechster is None:
            return WARTEZEIT
        return max(1, min(WARTEZEIT, naechster - time.time()))

    def _stand_pruefen(self, postfach: Postfach) -> None:
        uidvalidity, _ = self._speicher.lesestand(self.empfaenger.id)
        if uidvalidity == postfach.uidvalidity:
            return
        if uidvalidity is not None:
            log.warning("%s: Server hat die Mail-Nummern neu vergeben, beginne mit neuen Mails", self.empfaenger.name)
        # Beim ersten Start nur neue Mails melden, nicht das ganze Archiv.
        self._speicher.lesestand_neu(self.empfaenger.id, postfach.uidvalidity, postfach.uidnext - 1)

    def durchlauf(self, postfach: Postfach) -> bool:
        """Arbeitet alles Anstehende ab. Liefert, ob es etwas zu tun gab."""
        eid = self.empfaenger.id
        nachholen = self._nachholen.is_set()
        _, letzte = self._speicher.lesestand(eid)
        for bis_uid, koepfe in postfach.neue_koepfe(0 if nachholen else letzte or 0):
            uids = [k.uid for k in koepfe if k.hersteller and self.empfaenger.absender_erlaubt(k.absender)]
            if nachholen:
                self._speicher.mails_erneut_vormerken(eid, postfach.uidvalidity, uids)
            self._speicher.mails_vormerken(eid, postfach.uidvalidity, uids, bis_uid)
        if nachholen:
            # Erst jetzt löschen: Bricht die Verbindung vorher ab, geht der Auftrag nicht verloren.
            self._nachholen.clear()
        auftraege = self._speicher.faellige(eid)
        for auftrag in auftraege:
            if self._stopp.is_set() or not self._bearbeite(postfach, auftrag):
                break
        return bool(auftraege)

    def _bearbeite(self, postfach: Postfach, auftrag: Auftrag) -> bool:
        """Liefert False, wenn Telegram insgesamt gestört ist und der Rest warten soll."""
        papierkorb = auftrag.papierkorb
        if auftrag.status is Status.OFFEN:
            # IMAP-Fehler hier beenden die Sitzung, die Mail bleibt vorgemerkt.
            roh = postfach.lade(auftrag.uid)
            if roh is None:
                self._speicher.mail_status(auftrag.id, Status.VERLOREN, fehler="Nicht mehr im Posteingang")
                return True
            try:
                papierkorb = self._melde(auftrag, roh)
            except Exception as e:  # noqa: BLE001 - eine fehlerhafte Mail darf die übrigen nicht aufhalten
                warten = getattr(e, "warten", None) or _pause(auftrag.versuche)
                log.warning("%s: Mail %s nicht zugestellt: %s", self.empfaenger.name, auftrag.uid, e)
                self._speicher.mail_fehlgeschlagen(auftrag.id, str(e) or type(e).__name__, warten)
                # 400 betrifft nur diese Nachricht, alles andere auch die folgenden.
                if isinstance(e, TelegramFehler) and e.code != HTTPStatus.BAD_REQUEST:
                    self._speicher.offene_aufschieben(self.empfaenger.id, warten)
                    return False
                return True
            if papierkorb is None:
                self._speicher.mail_vergessen(auftrag.id)
                return True
            # Vor dem Verschieben festhalten: Scheitert es, wird nicht doppelt gemeldet.
            self._speicher.mail_status(auftrag.id, Status.ZUGESTELLT, papierkorb)

        if papierkorb:
            try:
                postfach.in_papierkorb(auftrag.uid)
            except (IMAPClientError, OSError, PostfachFehler) as e:
                self._speicher.mail_fehlgeschlagen(auftrag.id, str(e) or type(e).__name__, _pause(auftrag.versuche))
                log.warning("%s: Mail %s nicht verschoben: %s", self.empfaenger.name, auftrag.uid, e)
                return True
        self._speicher.mail_status(auftrag.id, Status.ERLEDIGT, papierkorb)
        return True

    def _melde(self, auftrag: Auftrag, roh: bytes) -> bool | None:
        """Meldet die Mail gemäß Regel. Liefert, ob sie in den Papierkorb soll, None für fremde Mails."""
        nachricht = lese_nachricht(roh)
        if not erkenne(nachricht):
            return None
        mail = parse(nachricht)
        eid = self.empfaenger.id
        box_id, anzeigename = self._speicher.box_gesehen(eid, mail)
        self._speicher.mail_beschreiben(auftrag.id, box_id, mail.typ, mail.betreff)
        regel = self._speicher.regel(eid, box_id, mail.typ)
        if regel.meldung is Meldung.AUS:
            return regel.papierkorb

        texte = formatiere_alle(mail, anzeigename or None, regel.bericht)
        stumm = regel.meldung is Meldung.STUMM
        aufnahme = next((a for a in mail.anhaenge if a.mime_typ.startswith("audio/")), None)
        if mail.typ is Typ.ANRUFBEANTWORTER and aufnahme and len(texte[0]) <= MAX_BILDUNTERSCHRIFT:
            self._drosseln()
            self._telegram.sende_aufnahme(texte[0], aufnahme.daten, aufnahme.name, stumm)
            return regel.papierkorb

        protokoll = ereignisprotokoll(mail, anzeigename or None) if regel.protokoll else None
        # Passt der letzte Text unter die Datei, kommt beides als eine Nachricht an.
        unterschrift = texte.pop() if protokoll and len(texte[-1]) <= MAX_BILDUNTERSCHRIFT else ""
        for text in texte:
            self._drosseln()
            self._telegram.sende_text(text, stumm)
        if protokoll:
            name, inhalt = protokoll
            self._drosseln()
            self._telegram.sende_datei(unterschrift, inhalt, name, "text/plain", stumm)
        return regel.papierkorb

    def _drosseln(self) -> None:
        self._stopp.wait(max(0, self._zuletzt_gesendet + SENDEABSTAND - time.monotonic()))
        self._zuletzt_gesendet = time.monotonic()


class Dienst:
    """Hält für jeden aktiven Empfänger einen Wächter am Laufen."""

    def __init__(self, speicher: Speicher, **optionen):
        self._speicher = speicher
        self._optionen = optionen
        self._waechter: dict[int, Waechter] = {}
        self._sperre = threading.Lock()

    def abgleichen(self) -> None:
        """Übernimmt geänderte Einstellungen, ohne die übrigen Empfänger zu stören."""
        with self._sperre:
            soll = {e.id: e for e in self._speicher.empfaenger(nur_aktive=True)}
            for eid, waechter in list(self._waechter.items()):
                if soll.get(eid) != waechter.empfaenger:
                    waechter.stoppen()
                # Erst ersetzen, wenn der alte Thread weg ist, sonst wird doppelt gemeldet.
                if not waechter.is_alive():
                    del self._waechter[eid]
            for eid, empfaenger in soll.items():
                if eid not in self._waechter:
                    waechter = Waechter(self._speicher, empfaenger, **self._optionen)
                    self._waechter[eid] = waechter
                    waechter.start()

    def nachholen(self, empfaenger_id: int) -> bool:
        """Liefert False, wenn der Empfänger gerade nicht verbunden ist."""
        with self._sperre:
            waechter = self._waechter.get(empfaenger_id)
            if not waechter or waechter.zustand != "verbunden":
                return False
            waechter.nachholen()
            return True

    def zustand(self) -> dict[int, tuple[str, str | None]]:
        with self._sperre:
            return {eid: (w.zustand, w.fehler) for eid, w in self._waechter.items()}

    def stoppen(self) -> None:
        with self._sperre:
            for waechter in self._waechter.values():
                waechter.stoppen()
            for waechter in self._waechter.values():
                waechter.join(timeout=8)
