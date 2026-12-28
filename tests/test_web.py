import re
import sqlite3
import tempfile
import unittest
from pathlib import Path

from fritzbot.mail import Berichtsinhalt, Hersteller, RouterMail, Typ
from fritzbot.speicher import Meldung, Speicher
from fritzbot.telegram import TelegramFehler
from fritzbot.web import erstelle_app
from fritzbot.web.kontext import MAX_FEHLVERSUCHE

PASSWORT = "ein-langes-passwort"
FORMULAR = {
    "name": "Familie",
    "aktiv": "on",
    "imap_host": "imap.example.com",
    "imap_port": "993",
    "sicherheit": "tls",
    "imap_benutzer": "u",
    "imap_passwort": "IMAPGEHEIM",
    "telegram_token": "BOTGEHEIM",
    "telegram_chat_id": "42",
}


def geraet(name, hersteller=Hersteller.FRITZBOX):
    return RouterMail(Typ.SONSTIGES, name, f"{name} <b@example.com>", None, "", hersteller=hersteller)


class FalscherDienst:
    abgleiche = 0
    verbunden = True
    nachgeholt = None

    def abgleichen(self):
        self.abgleiche += 1

    def zustand(self):
        return {}

    def nachholen(self, empfaenger_id):
        self.nachgeholt = empfaenger_id
        return self.verbunden


class FalschesTelegram:
    chat_liste = ()

    def __init__(self, token, chat_id):
        self.token = token

    def bot_name(self):
        if self.token != "BOTGEHEIM":
            raise TelegramFehler("x", code=401)
        return "testbot"

    def chats(self):
        return self.chat_liste

    def sende_text(self, text):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass


class Web(unittest.TestCase):
    def setUp(self):
        ordner = tempfile.TemporaryDirectory()
        self.addCleanup(ordner.cleanup)
        self.speicher = Speicher(Path(ordner.name) / "t.db")
        self.dienst = FalscherDienst()
        self.geprueft = []
        self.app = erstelle_app(
            self.speicher,
            self.dienst,
            telegram=FalschesTelegram,
            pruefe_postfach=lambda e: self.geprueft.append(e) or "Trash",
        )
        self.c = self.app.test_client()

    def sende(self, pfad, c=None, **daten):
        c = c or self.c
        token = re.search(r'name="csrf" value="([^"]+)"', c.get("/passwort", follow_redirects=True).text)[1]
        return c.post(pfad, data={"csrf": token, **daten}, follow_redirects=True)

    def einrichten(self):
        self.assertIn("Noch kein Empfänger", self.sende("/einrichten", neu=PASSWORT, wiederholung=PASSWORT).text)

    def anlegen(self):
        self.einrichten()
        self.sende("/empfaenger/neu", **FORMULAR)
        return self.speicher.empfaenger()[0].id

    def test_ohne_anmeldung_kein_zugriff(self):
        eid = self.anlegen()
        fremd = self.app.test_client()
        for pfad in ("/", f"/empfaenger/{eid}", f"/empfaenger/{eid}/bearbeiten", "/einrichten"):
            antwort = fremd.get(pfad, follow_redirects=True)
            self.assertEqual(antwort.request.path, "/login", pfad)
        self.sende(f"/empfaenger/{eid}/loeschen", c=fremd)
        self.assertEqual(self.sende("/pruefen/telegram", c=fremd).status_code, 401)
        self.assertEqual(len(self.speicher.empfaenger()), 1)

    def test_passwort_nur_einmal_festlegbar(self):
        self.einrichten()
        alt = self.speicher.einstellung("passwort")
        self.sende("/einrichten", c=self.app.test_client(), neu="x" * 12, wiederholung="x" * 12)
        self.assertEqual(self.speicher.einstellung("passwort"), alt)

    def test_symbole_ohne_anmeldung(self):
        for datei, anfang in (("favicon.ico", b"\0\0\1\0"), ("apple-touch-icon.png", b"\x89PNG")):
            with self.app.test_client().get(f"/{datei}") as antwort:
                self.assertEqual((antwort.status_code, antwort.data[:4]), (200, anfang))

    def test_csrf(self):
        eid = self.anlegen()
        self.assertEqual(self.c.post(f"/empfaenger/{eid}/loeschen").status_code, 400)
        self.assertEqual(self.c.post(f"/empfaenger/{eid}/loeschen", data={"csrf": "ä"}).status_code, 400)
        self.assertEqual(len(self.speicher.empfaenger()), 1)

    def test_login_und_sperre(self):
        self.einrichten()
        c = self.app.test_client()
        self.assertIn("Empfänger", self.sende("/login", c=c, passwort=PASSWORT).text)
        c = self.app.test_client()
        for _ in range(MAX_FEHLVERSUCHE):
            self.assertIn("falsch", self.sende("/login", c=c, passwort="nein").text)
        self.assertIn("Zu viele", self.sende("/login", c=c, passwort=PASSWORT).text)

    def test_passwortwechsel_meldet_andere_ab(self):
        self.einrichten()
        anderer = self.app.test_client()
        self.sende("/login", c=anderer, passwort=PASSWORT)
        self.sende("/passwort", alt=PASSWORT, neu="noch-ein-passwort", wiederholung="noch-ein-passwort")
        self.assertEqual(self.c.get("/").status_code, 200)
        self.assertEqual(anderer.get("/").status_code, 302)

    def test_geheimnisse_erscheinen_nie(self):
        eid = self.anlegen()
        for pfad in ("/", f"/empfaenger/{eid}", f"/empfaenger/{eid}/mails", f"/empfaenger/{eid}/bearbeiten"):
            self.assertNotIn("GEHEIM", self.c.get(pfad).text)

    def test_bearbeiten_behaelt_geheimnisse(self):
        eid = self.anlegen()
        neu = {**FORMULAR, "name": "Neu", "imap_passwort": "", "telegram_token": ""}
        self.sende(f"/empfaenger/{eid}/bearbeiten", **neu)
        e = self.speicher.empfaenger()[0]
        self.assertEqual((e.name, e.imap_passwort, e.telegram_token), ("Neu", "IMAPGEHEIM", "BOTGEHEIM"))
        self.assertEqual(self.dienst.abgleiche, 2)

    def test_gespeichertes_passwort_geht_nicht_an_anderen_server(self):
        eid = self.anlegen()
        daten = {**FORMULAR, "id": eid, "imap_passwort": "", "imap_host": "boese.example.com"}
        self.assertFalse(self.sende("/pruefen/postfach", **daten).json["ok"])
        self.assertIn("neu eingeben", self.sende(f"/empfaenger/{eid}/bearbeiten", **daten).text)
        self.assertEqual(self.geprueft, [])
        self.assertEqual(self.speicher.empfaenger()[0].imap_host, "imap.example.com")

    def test_pflichtfelder(self):
        self.einrichten()
        self.assertIn("Chat-ID fehlt", self.sende("/empfaenger/neu", **{**FORMULAR, "telegram_chat_id": ""}).text)
        self.assertIn("Port muss", self.sende("/empfaenger/neu", **{**FORMULAR, "imap_port": "abc"}).text)
        self.assertEqual(self.speicher.empfaenger(), [])

    def test_regeln(self):
        eid = self.anlegen()
        box, _ = self.speicher.box_gesehen(eid, geraet("<script>"))
        self.sende(f"/empfaenger/{eid}/regeln", **{"meldung-anruf": "aus", "papierkorb-anruf": "nein"})
        self.sende(f"/empfaenger/{eid}/regeln", box=box, anzeigename="Büro", **{"meldung-anruf": "stumm"})
        self.assertEqual(self.speicher.regel(eid, 0, "anruf").meldung, Meldung.AUS)
        regel = self.speicher.regel(eid, box, "anruf")
        self.assertEqual((regel.meldung, regel.papierkorb), (Meldung.STUMM, False))
        seite = self.c.get(f"/empfaenger/{eid}?box={box}").text
        self.assertIn("Büro", seite)
        self.assertIn("wie alle (aus)", seite)
        self.assertNotIn("<script>", seite)
        # Zurück auf "wie alle" entfernt die eigene Regel wieder.
        self.sende(f"/empfaenger/{eid}/regeln", box=box, **{"meldung-anruf": ""})
        self.assertEqual(self.speicher.regeln(eid, box), {})

    def test_pruefungen(self):
        self.einrichten()
        self.assertEqual(self.sende("/pruefen/postfach", **FORMULAR).json["text"], "Verbunden. Papierkorb: Trash")
        self.assertIn("@testbot", self.sende("/pruefen/chats", **FORMULAR).json["text"])
        FalschesTelegram.chat_liste = [{"id": "42", "name": "Max"}]
        self.addCleanup(setattr, FalschesTelegram, "chat_liste", ())
        self.assertEqual(self.sende("/pruefen/chats", **FORMULAR).json["chats"][0]["id"], "42")
        falsch = self.sende("/pruefen/chats", **{**FORMULAR, "telegram_token": "x"}).json
        self.assertEqual(falsch["text"], "Das Bot-Token ist ungültig")

    def test_berichtsumfang(self):
        eid = self.anlegen()
        box, _ = self.speicher.box_gesehen(eid, geraet("b"))
        self.sende(f"/empfaenger/{eid}/regeln", bericht="anrufe", protokoll="ja", **{"meldung-bericht": "an"})
        self.assertEqual(self.speicher.regel(eid, box, "bericht").bericht, Berichtsinhalt.ANRUFE)
        self.assertEqual(self.speicher.regel(eid, box, "anruf").bericht, Berichtsinhalt.KURZ)
        self.assertTrue(self.speicher.regel(eid, box, "bericht").protokoll)
        self.assertFalse(self.speicher.regel(eid, box, "anruf").protokoll)
        self.assertRegex(self.c.get(f"/empfaenger/{eid}").text, r'value="ja" selected>als Textdatei')
        self.sende(f"/empfaenger/{eid}/regeln", box=box, bericht="alles", **{"meldung-bericht": ""})
        self.assertEqual(self.speicher.regel(eid, box, "bericht").bericht, Berichtsinhalt.ALLES)
        self.assertEqual(self.speicher.regel(eid, 0, "bericht").bericht, Berichtsinhalt.ANRUFE)
        self.assertIn("wie alle (mit Anrufliste)", self.c.get(f"/empfaenger/{eid}?box={box}").text)

    def test_speedport_symbol_und_typen(self):
        eid = self.anlegen()
        fritz, _ = self.speicher.box_gesehen(eid, geraet("f"))
        self.assertNotIn("meldung-vpn", self.c.get(f"/empfaenger/{eid}").text)
        speed, _ = self.speicher.box_gesehen(eid, geraet("s", Hersteller.SPEEDPORT))
        alle = self.c.get(f"/empfaenger/{eid}").text
        for teil in ('class="symbol fritzbox"', 'class="symbol speedport"', "meldung-vpn", "meldung-bericht"):
            self.assertIn(teil, alle)
        for box, da, fehlt in ((fritz, "meldung-bericht", "meldung-vpn"), (speed, "meldung-vpn", "meldung-bericht")):
            seite = self.c.get(f"/empfaenger/{eid}?box={box}").text
            self.assertIn(da, seite)
            self.assertNotIn(fehlt, seite)

    def test_ausgeblendete_typen_behalten_ihre_regel(self):
        eid = self.anlegen()
        self.speicher.regel_setzen(eid, "vpn", meldung=Meldung.AUS)
        self.sende(f"/empfaenger/{eid}/regeln", **{"meldung-anruf": "stumm"})
        self.assertEqual(self.speicher.regel(eid, 0, "vpn").meldung, Meldung.AUS)

    def test_alte_datenbank_wird_ergaenzt(self):
        eid = self.anlegen()
        self.speicher.regel_setzen(eid, "bericht", meldung=Meldung.STUMM, papierkorb=False)
        db = sqlite3.connect(self.speicher.pfad)
        db.execute("ALTER TABLE regel DROP COLUMN bericht")
        db.execute("ALTER TABLE regel DROP COLUMN protokoll")
        db.execute("ALTER TABLE box DROP COLUMN hersteller")
        db.close()
        regel = Speicher(self.speicher.pfad).regel(eid, 0, "bericht")
        self.assertEqual((regel.meldung, regel.papierkorb, regel.bericht), (Meldung.STUMM, False, Berichtsinhalt.KURZ))

    def test_nachholen(self):
        eid = self.anlegen()
        self.assertIn("wird jetzt verarbeitet", self.sende(f"/empfaenger/{eid}/nachholen").text)
        self.assertEqual(self.dienst.nachgeholt, eid)
        self.dienst.verbunden = False
        self.assertIn("nicht verbunden", self.sende(f"/empfaenger/{eid}/nachholen").text)
        self.assertEqual(self.c.get(f"/empfaenger/{eid}/nachholen").status_code, 405)

    def test_loeschen(self):
        eid = self.anlegen()
        self.sende(f"/empfaenger/{eid}/loeschen")
        self.assertEqual(self.speicher.empfaenger(), [])


if __name__ == "__main__":
    unittest.main()
