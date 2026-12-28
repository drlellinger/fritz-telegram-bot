import logging
import os
import signal
import sys
import threading
import time

from waitress import create_server

from .dienst import Dienst
from .speicher import Speicher
from .web import erstelle_app

log = logging.getLogger("fritzbot")
EIN_TAG = 24 * 60 * 60


def _an(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in ("1", "true", "ja", "yes", "on")


def main() -> None:
    logging.basicConfig(
        level=os.environ.get("LOG_LEVEL", "INFO").upper(), format="%(asctime)s %(levelname)s %(message)s"
    )
    speicher = Speicher(os.environ.get("DATENBANK", "data/fritzbot.db"))

    if sys.argv[1:] == ["passwort-zuruecksetzen"]:
        speicher.einstellung_loeschen("passwort")
        print("Passwort entfernt. Beim nächsten Aufruf des Webinterfaces ein neues festlegen.")
        return
    if sys.argv[1:]:
        sys.exit("Aufruf: python -m fritzbot [passwort-zuruecksetzen]")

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
