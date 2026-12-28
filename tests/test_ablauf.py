"""Ganzer Ablauf gegen einen echten IMAP-Server (pymap) und eine nachgebaute Telegram-API."""

import json
import re
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from email.parser import BytesParser
from email.policy import HTTP
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.util import find_spec
from pathlib import Path
from urllib.parse import parse_qs

from imapclient import IMAPClient

from fritzbot.dienst import Dienst, Waechter, _verbindungspause
from fritzbot.postfach import Postfach
from fritzbot.schluessel import Schluessel
from fritzbot.speicher import Meldung, Speicher, Status
from fritzbot.telegram import Telegram

from .test_mails import mail, speedport, tabelle


class FalschesTelegram(ThreadingHTTPServer):
    def __init__(self):
        super().__init__(("127.0.0.1", 0), _Antwort)
        self.aufrufe = []
        self.fehler = []  # (HTTP-Code, Antwort) für die nächsten Aufrufe
        threading.Thread(target=self.serve_forever, daemon=True).start()

    @property
    def texte(self):
        return [d.get("text") or d.get("caption") for _, d in self.aufrufe]


class _Antwort(BaseHTTPRequestHandler):
    def do_POST(self):
        roh = self.rfile.read(int(self.headers["Content-Length"]))
        art = self.headers["Content-Type"]
        if art.startswith("multipart/"):
            m = BytesParser(policy=HTTP).parsebytes(b"Content-Type: " + art.encode() + b"\r\n\r\n" + roh)
            daten = {
                p.get_param("name", header="content-disposition"): p.get_payload(decode=True)
                if p.get_filename()
                else p.get_payload(decode=True).decode()
                for p in m.iter_parts()
            }
        else:
            daten = {k: v[0] for k, v in parse_qs(roh.decode()).items()}
        if self.server.fehler:
            code, antwort = self.server.fehler.pop(0)
        else:
            self.server.aufrufe.append((self.path.rsplit("/", 1)[1], daten))
            code, antwort = 200, {"ok": True, "result": {}}
        inhalt = json.dumps(antwort).encode()
        self.send_response(code)
        self.send_header("Content-Length", str(len(inhalt)))
        self.end_headers()
        self.wfile.write(inhalt)

    def log_message(self, *_):
        pass


@unittest.skipUnless(find_spec("pymap"), "pymap fehlt (requirements-dev.txt)")
class Ablauf(unittest.TestCase):
    def setUp(self):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        server = subprocess.Popen(
            # pymap hält seine IDLE-Tasks nicht fest, die Speicherbereinigung beendet sie sonst mittendrin.
            [
                sys.executable,
                "-c",
                "import gc; gc.disable(); from pymap.main import main; main()",
                "--host",
                "127.0.0.1",
                "--port",
                str(self.port),
                "--no-tls",
                "dict",
                "--demo-user",
                "u",
                "--demo-password",
                "p",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        self.addCleanup(server.wait)
        self.addCleanup(server.kill)
        for _ in range(100):
            try:
                self.client = self.verbinden()
                break
            except OSError:
                time.sleep(0.1)
        self.addCleanup(self.client.shutdown)
        self.client.create_folder("Papierkorb")

        self.telegram = FalschesTelegram()
        self.addCleanup(self.telegram.server_close)
        self.addCleanup(self.telegram.shutdown)
        ordner = tempfile.TemporaryDirectory()
        self.addCleanup(ordner.cleanup)
        self.speicher = Speicher(Path(ordner.name) / "test.db", Schluessel.laden(Path(ordner.name) / "schluessel"))
        self.eid = self.speicher.empfaenger_anlegen(
            self.speicher.benutzer_anlegen("test", "x"),
            name="Test",
            imap_host="127.0.0.1",
            imap_benutzer="u",
            imap_passwort="p",
            telegram_token="geheim",
            telegram_chat_id="1",
        )

    def verbinden(self, _=None):
        c = IMAPClient("127.0.0.1", self.port, ssl=False, timeout=10)
        c.login("u", "p")
        return c

    def waechter(self):
        basis = f"http://127.0.0.1:{self.telegram.server_port}"
        w = Waechter(
            self.speicher,
            self.speicher.empfaenger()[0],
            verbinden=self.verbinden,
            telegram=Telegram("geheim", "1", basis),
        )
        self.addCleanup(w._telegram.schliessen)
        p = Postfach(self.verbinden())
        self.addCleanup(p.schliessen)
        w._stand_pruefen(p)
        return w, p

    def einwerfen(self, nachricht):
        self.client.append("INBOX", nachricht.as_bytes())

    def anzahl(self, ordner):
        return self.client.folder_status(ordner, ["MESSAGES"])[b"MESSAGES"]

    def anruf(self, name="Max", **k):
        return mail(f"Anruf von {name} (1)", tabelle(("Anruf von:", f"{name} (1)")), **k)

    def sofort_faellig(self):
        with self.speicher._db() as db:
            db.execute("UPDATE mail SET naechster_versuch = 0")

    def test_melden_und_verschieben(self):
        self.einwerfen(self.anruf("Alt"))
        w, p = self.waechter()
        self.einwerfen(self.anruf("Neu"))
        self.einwerfen(self.anruf("Privat", message_id="<x@example.com>"))
        w.durchlauf(p)
        w.durchlauf(p)
        self.assertEqual(len(self.telegram.aufrufe), 1)
        self.assertIn("Neu", self.telegram.texte[0])
        self.assertEqual((self.anzahl("INBOX"), self.anzahl("Papierkorb")), (2, 1))
        self.client.select_folder("INBOX", readonly=True)
        self.assertEqual(len(self.client.search("UNSEEN")), 2)

    def test_telegram_fehler_laesst_mail_liegen(self):
        w, p = self.waechter()
        self.einwerfen(self.anruf())
        self.telegram.fehler = [(429, {"ok": False, "description": "zu viel", "parameters": {"retry_after": 99}})]
        w.durchlauf(p)
        self.assertEqual((self.anzahl("INBOX"), self.anzahl("Papierkorb")), (1, 0))
        self.assertGreater(self.speicher.naechster_versuch(self.eid), time.time() + 90)
        self.sofort_faellig()
        w.durchlauf(p)
        self.assertEqual((len(self.telegram.aufrufe), self.anzahl("INBOX")), (1, 0))

    def test_posteingang_nachholen(self):
        self.einwerfen(self.anruf("Alt"))
        self.einwerfen(self.anruf("Privat", message_id="<x@example.com>"))
        self.speicher.regel_setzen(self.eid, "anruf", meldung=Meldung.AN, papierkorb=False)
        w, p = self.waechter()
        self.einwerfen(self.anruf("Neu"))
        w.durchlauf(p)
        stand = self.speicher.lesestand(self.eid)
        w.nachholen()
        w.durchlauf(p)
        w.durchlauf(p)
        # "Neu" lag noch im Posteingang und wird deshalb auf Wunsch erneut gemeldet.
        self.assertEqual([re.search("Alt|Neu|Privat", t)[0] for t in self.telegram.texte], ["Neu", "Alt", "Neu"])
        self.assertEqual(self.speicher.lesestand(self.eid), stand)
        self.speicher.regel_setzen(self.eid, "anruf", meldung=Meldung.AUS, papierkorb=True)
        w.nachholen()
        w.durchlauf(p)
        self.assertEqual((len(self.telegram.aufrufe), self.anzahl("INBOX"), self.anzahl("Papierkorb")), (3, 1, 2))

    def test_telegram_bremse_haelt_alle_auf(self):
        w, p = self.waechter()
        for name in ("A", "B", "C"):
            self.einwerfen(self.anruf(name))
        bremse = (429, {"ok": False, "description": "zu viel", "parameters": {"retry_after": 5}})
        self.telegram.fehler = [bremse]
        w.durchlauf(p)
        self.assertEqual((self.telegram.aufrufe, self.telegram.fehler), ([], []))
        self.assertEqual((self.speicher.faellige(self.eid), self.speicher.anzahl_wartend(self.eid)), ([], 3))
        self.sofort_faellig()
        w.durchlauf(p)
        self.assertEqual((len(self.telegram.aufrufe), self.anzahl("Papierkorb")), (3, 3))

    def test_verschieben_scheitert_ohne_doppelte_meldung(self):
        self.client.delete_folder("Papierkorb")
        w, p = self.waechter()
        self.einwerfen(self.anruf())
        w.durchlauf(p)
        self.assertEqual(self.speicher.letzte_mails(self.eid)[0]["status"], Status.ZUGESTELLT)
        self.client.create_folder("Papierkorb")
        self.sofort_faellig()
        w.durchlauf(p)
        self.assertEqual((len(self.telegram.aufrufe), self.anzahl("Papierkorb")), (1, 1))

    def test_regeln_je_box(self):
        w, p = self.waechter()
        self.einwerfen(self.anruf(absender="eins.local"))
        self.einwerfen(self.anruf(absender="zwei.local"))
        w.durchlauf(p)
        eins, _ = self.speicher.boxen(self.eid)
        self.speicher.box_umbenennen(eins["id"], "Büro")
        self.speicher.regel_setzen(self.eid, "anruf", meldung=Meldung.AUS, papierkorb=False)
        self.speicher.regel_setzen(self.eid, "anruf", meldung=Meldung.STUMM, box_id=eins["id"])
        self.einwerfen(self.anruf(absender="eins.local"))
        self.einwerfen(self.anruf(absender="zwei.local"))
        w.durchlauf(p)
        self.assertEqual(len(self.telegram.aufrufe), 3)
        daten = self.telegram.aufrufe[2][1]
        self.assertIn("Büro", daten["text"])
        self.assertEqual(daten["disable_notification"], "true")
        # "papierkorb=False" gilt auch für Box eins, weil sie dazu nichts festlegt.
        self.assertEqual((self.anzahl("INBOX"), self.anzahl("Papierkorb")), (2, 2))

    def test_erlaubte_absender(self):
        self.speicher.empfaenger_aendern(self.eid, erlaubte_absender="andere@example.com")
        w, p = self.waechter()
        self.einwerfen(self.anruf())
        w.durchlauf(p)
        self.assertEqual((self.telegram.aufrufe, self.anzahl("INBOX")), ([], 1))

    def test_aufnahme(self):
        w, p = self.waechter()
        m = mail("Nachricht von Max (1)", tabelle(("Anruf von:", "Max (1)")))
        m.add_attachment(b"RIFFkaputt", maintype="audio", subtype="x-wav", filename="a.wav")
        self.einwerfen(m)
        w.durchlauf(p)
        methode, daten = self.telegram.aufrufe[0]
        self.assertEqual((methode, daten["document"]), ("sendDocument", b"RIFFkaputt"))
        self.assertIn("Max", daten["caption"])

    def test_speedport_und_nachahmer(self):
        w, p = self.waechter()
        self.einwerfen(speedport("Neue Firmware verfügbar", tabelle(("Neue Firmware Version: 1.2",))))
        self.einwerfen(mail("Angebot", tabelle(("Kaufen!",)), absender="Speedport Shop", message_id="<2@example.com>"))
        w.durchlauf(p)
        self.assertEqual(len(self.telegram.aufrufe), 1)
        self.assertIn("1.2", self.telegram.texte[0])
        self.assertEqual((self.anzahl("INBOX"), self.anzahl("Papierkorb")), (1, 1))
        self.assertEqual([b["hersteller"] for b in self.speicher.boxen(self.eid)], ["speedport"])
        self.assertEqual(len(self.speicher.letzte_mails(self.eid)), 1)

    def test_protokoll_als_datei(self):
        w, p = self.waechter()
        bericht = mail(
            "FRITZ!Box-Info: Nutzungs- und Verbindungsdaten vom 01.02.2026 bis 07.02.2026",
            tabelle(*[("01.02.26 10:00:00", "Wichtig")] * 3, kopf=("Datum", "Ereignis")),
        )
        self.einwerfen(bericht)
        w.durchlauf(p)
        self.speicher.regel_setzen(self.eid, "bericht", protokoll=True)
        self.einwerfen(bericht)
        w.durchlauf(p)
        (erst, _), (zweit, daten) = self.telegram.aufrufe
        self.assertEqual((erst, zweit), ("sendMessage", "sendDocument"))
        self.assertIn("Ereignisse: 3", daten["caption"])
        self.assertEqual(daten["document"].decode("utf-8-sig").count("Wichtig"), 3)
        self.assertEqual(self.anzahl("Papierkorb"), 2)

    def test_dienst_meldet_laufend_und_uebernimmt_aenderungen(self):
        basis = f"http://127.0.0.1:{self.telegram.server_port}"
        d = Dienst(self.speicher, verbinden=self.verbinden, telegram=Telegram("geheim", "1", basis))
        self.addCleanup(d.stoppen)
        d.abgleichen()
        self.warte_auf(lambda: d.zustand()[self.eid][0] == "verbunden")
        time.sleep(0.5)
        beginn = time.monotonic()
        self.einwerfen(self.anruf())
        self.warte_auf(lambda: self.anzahl("Papierkorb") == 1)
        self.assertLess(time.monotonic() - beginn, 5)
        # Nachholen weckt den wartenden Dienst auf.
        self.speicher.regel_setzen(self.eid, "anruf", meldung=Meldung.AN, papierkorb=False)
        self.einwerfen(self.anruf())
        self.warte_auf(lambda: len(self.telegram.aufrufe) == 2)
        self.assertTrue(d.nachholen(self.eid))
        self.warte_auf(lambda: len(self.telegram.aufrufe) == 3)
        self.speicher.empfaenger_aendern(self.eid, aktiv=0)
        self.warte_auf(lambda: d.abgleichen() or not d.zustand())

    def warte_auf(self, bedingung):
        ende = time.monotonic() + 15
        while not bedingung():
            self.assertLess(time.monotonic(), ende, "Zeit abgelaufen")
            time.sleep(0.1)


class Verbindungspause(unittest.TestCase):
    def test_pausen(self):
        self.assertEqual(_verbindungspause(0, 0), (30, 1))
        self.assertEqual(_verbindungspause(1, 10), (60, 2))
        self.assertEqual(_verbindungspause(20, 0)[0], 900)
        self.assertEqual(_verbindungspause(4, 150), (5, 0))


class Geheimnisse(unittest.TestCase):
    def test_token_nicht_in_fehlermeldung(self):
        t = Telegram("GEHEIM", "1", "http://127.0.0.1:1")
        self.addCleanup(t.schliessen)
        with self.assertRaises(Exception) as f:
            t.sende_text("x")
        self.assertNotIn("GEHEIM", str(f.exception))


if __name__ == "__main__":
    unittest.main()
