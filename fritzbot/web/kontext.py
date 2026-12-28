"""Gemeinsam genutzte Objekte der Webseiten."""

import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field

from flask import abort, current_app, g

from ..dienst import Dienst
from ..speicher import Empfaenger, Speicher
from ..telegram import Telegram

MAX_FEHLVERSUCHE = 5
SPERRZEIT = 300


class Anmeldesperre:
    """Bremst das Durchprobieren von Passwörtern je Absenderadresse."""

    def __init__(self):
        self._versuche: dict[str, list[float]] = {}
        self._sperre = threading.Lock()

    def versuch_erlaubt(self, adresse: str) -> bool:
        """Zählt den Versuch gleich mit, damit parallele Anfragen nichts gewinnen."""
        jetzt = time.monotonic()
        with self._sperre:
            self._versuche = {a: f for a, z in self._versuche.items() if (f := [t for t in z if jetzt - t < SPERRZEIT])}
            zeiten = self._versuche.setdefault(adresse, [])
            if len(zeiten) >= MAX_FEHLVERSUCHE:
                return False
            zeiten.append(jetzt)
            return True

    def erfolg(self, adresse: str) -> None:
        with self._sperre:
            # Nur den eigenen Versuch streichen. Sonst könnte ein Benutzer mit seinem Passwort
            # den Zähler zurücksetzen und nebenbei fremde Passwörter durchprobieren.
            if zeiten := self._versuche.get(adresse):
                zeiten.pop()


@dataclass
class Kontext:
    speicher: Speicher
    dienst: Dienst
    pruefe_postfach: Callable[[Empfaenger], str]
    telegram: type[Telegram]
    anmeldesperre: Anmeldesperre = field(default_factory=Anmeldesperre)

    def empfaenger(self, empfaenger_id: int) -> Empfaenger:
        """Der Empfänger mit dieser Nummer, sonst Fehlerseite 404. Fremde gelten als nicht vorhanden."""
        return next((e for e in self.eigene_empfaenger() if e.id == empfaenger_id), None) or abort(404)

    def eigene_empfaenger(self) -> list[Empfaenger]:
        return self.speicher.empfaenger(benutzer_id=g.benutzer.id)

    def zustand(self, e: Empfaenger) -> tuple[str, str | None]:
        if not e.aktiv:
            return "pausiert", None
        return self.dienst.zustand().get(e.id, ("startet", None))


def kontext() -> Kontext:
    return current_app.extensions["fritzbot"]
