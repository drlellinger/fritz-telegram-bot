import logging
import os
import secrets
import signal
import sys
import threading
import time

from waitress import create_server
from werkzeug.security import generate_password_hash

from .dienst import Dienst
from .schluessel import Schluessel, SchluesselFehler
from .speicher import Speicher
from .web import erstelle_app

log = logging.getLogger("fritzbot")
EIN_TAG = 24 * 60 * 60


def _an(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in ("1", "true", "ja", "yes", "on")


def _passwort_zuruecksetzen(speicher: Speicher, name: str | None) -> None:
    konten = speicher.alle_benutzer()
    if not konten:
        sys.exit("Es gibt noch keinen Benutzer. Bitte das Webinterface öffnen und einen anlegen.")
    if name is None and len(konten) == 1:
        name = konten[0].name
    b = speicher.benutzer_mit_namen(name or "")
    if not b:
        sys.exit(f"Bitte einen Benutzer angeben: {', '.join(k.name for k in konten)}")
    passwort = secrets.token_urlsafe(12)
    speicher.passwort_setzen(b.id, generate_password_hash(passwort))
    print(f"Neues Passwort für {b.name}: {passwort}\nBitte nach dem Anmelden ändern.")


def _oeffne_speicher() -> Speicher:
    try:
        schluessel = Schluessel.laden(os.environ.get("SCHLUESSEL", "data/schluessel"))
    except SchluesselFehler as e:
        sys.exit(str(e))
    return Speicher(os.environ.get("DATENBANK", "data/fritzbot.db"), schluessel)


def _kommando(speicher: Speicher) -> None:
    match sys.argv[1:]:
        case ["passwort-zuruecksetzen", *name] if len(name) <= 1:
            _passwort_zuruecksetzen(speicher, *name or [None])
        case ["zugangsdaten-verwerfen"]:
            speicher.zugangsdaten_verwerfen()
            print(
                "Alle Empfänger sind pausiert. Bitte die Zugangsdaten im Webinterface neu eingeben."
            )
        case _:
            sys.exit("Aufruf: python -m fritzbot [passwort-zuruecksetzen [BENUTZER] | zugangsdaten-verwerfen]")


def main() -> None:
    logging.basicConfig(
        level=os.environ.get("LOG_LEVEL", "INFO").upper(), format="%(asctime)s %(levelname)s %(message)s"
    )
    speicher = _oeffne_speicher()

    if sys.argv[1:]:
        _kommando(speicher)
        return
    if not speicher.schluessel_passt():
        sys.exit(
            "Der Schlüssel passt nicht zu den gespeicherten Zugangsdaten. Bitte die alte Schlüsseldatei zurückspielen "
            "oder die Zugangsdaten mit „python -m fritzbot zugangsdaten-verwerfen“ löschen und neu eingeben."
        )

    dienst = Dienst(speicher)
    ende = threading.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: ende.set())

    app = erstelle_app(speicher, dienst, hinter_proxy=_an("REVERSE_PROXY"))
    # ProxyFix wertet die X-Forwarded-Header aus, waitress darf sie nicht vorher entfernen.
    server = create_server(
        app,
        host=os.environ.get("WEB_HOST", "127.0.0.1"),
        port=int(os.environ.get("PORT", "8080")),
        threads=4,
        clear_untrusted_proxy_headers=not _an("REVERSE_PROXY"),
        ident=None,
    )
    threading.Thread(target=server.run, name="web", daemon=True).start()
    log.info("Webinterface läuft auf Port %s", os.environ.get("PORT", "8080"))

    aufgeraeumt = 0.0
    while not ende.is_set():
        dienst.abgleichen()
        if time.time() - aufgeraeumt > EIN_TAG:
            speicher.aufraeumen()
            aufgeraeumt = time.time()
        ende.wait(5)
    log.info("Wird beendet")
    dienst.stoppen()


if __name__ == "__main__":
    main()
