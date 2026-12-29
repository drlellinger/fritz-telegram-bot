import io
import json
import re
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fritzbot.mail import Berichtsinhalt, Hersteller, RouterMail, Typ
from fritzbot.schluessel import Schluessel, SchluesselFehler, mit_passwort_entschluesseln, mit_passwort_verschluesseln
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
        self.ordner = Path(ordner.name)
        self.schluessel = Schluessel.laden(self.ordner / "schluessel")
        self.speicher = Speicher(self.ordner / "t.db", self.schluessel)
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
        self.assertIn(
            "Noch kein Empfänger", self.sende("/einrichten", name="Chef", neu=PASSWORT, wiederholung=PASSWORT).text
        )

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
        alt = self.speicher.alle_benutzer()
        self.sende("/einrichten", c=self.app.test_client(), name="Dieb", neu="x" * 12, wiederholung="x" * 12)
        self.assertEqual(self.speicher.alle_benutzer(), alt)
        self.assertIsNone(self.speicher.ersten_benutzer_anlegen("Dieb", "x"))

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
        self.assertIn("Empfänger", self.sende("/login", c=c, name="chef", passwort=PASSWORT).text)
        c = self.app.test_client()
        for i in range(MAX_FEHLVERSUCHE):
            # Unbekannter Name und falsches Passwort sind nicht unterscheidbar.
            antwort = self.sende("/login", c=c, name=("Chef", "Niemand")[i % 2], passwort="nein").text
            self.assertIn("Benutzername oder Passwort ist falsch", antwort)
        self.assertIn("Zu viele", self.sende("/login", c=c, name="Chef", passwort=PASSWORT).text)

    def test_eigene_anmeldung_setzt_sperre_nicht_zurueck(self):
        self.einrichten()
        c = self.app.test_client()
        for _ in range(MAX_FEHLVERSUCHE - 1):
            self.sende("/login", c=c, name="Chef", passwort="nein")
        self.sende("/login", c=self.app.test_client(), name="Chef", passwort=PASSWORT)
        self.sende("/login", c=c, name="Chef", passwort="nein")
        self.assertIn("Zu viele", self.sende("/login", c=c, name="Chef", passwort=PASSWORT).text)

    def test_passwortwechsel_meldet_andere_ab(self):
        self.einrichten()
        anderer = self.app.test_client()
        self.sende("/login", c=anderer, name="Chef", passwort=PASSWORT)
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

    def test_pruefung_verraet_keine_einzelheiten(self):
        self.einrichten()
        for fehler in (TelegramFehler("INTERN", code=400), TelegramFehler("INTERN", code=500), ValueError("INTERN")):
            with (
                self.subTest(fehler=fehler),
                mock.patch.object(FalschesTelegram, "sende_text", side_effect=fehler),
                self.assertLogs("fritzbot.postfach", "WARNING") as protokoll,
            ):
                antwort = self.sende("/pruefen/telegram", **FORMULAR).json
                self.assertFalse(antwort["ok"])
                self.assertNotIn("INTERN", antwort["text"])
                self.assertIn("INTERN", protokoll.output[0])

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
        # Stand vor der Mehrbenutzerversion: ein Passwort, Empfänger ohne Besitzer.
        sql = db.execute("SELECT sql FROM sqlite_master WHERE name = 'empfaenger'").fetchone()[0]
        db.execute(re.sub(r"\n *benutzer_id .*", "", sql).replace("TABLE empfaenger", "TABLE neu"))
        spalten = ", ".join(z[1] for z in db.execute("PRAGMA table_info(neu)"))
        db.execute(f"INSERT INTO neu ({spalten}) SELECT {spalten} FROM empfaenger")
        db.execute("PRAGMA legacy_alter_table = ON")
        db.execute("INSERT INTO einstellung SELECT 'passwort', passwort FROM benutzer")
        db.execute("UPDATE neu SET imap_passwort = 'IMAPGEHEIM', telegram_token = 'BOTGEHEIM'")
        db.execute("INSERT INTO einstellung VALUES ('sitzungsschluessel', 'SITZUNGGEHEIM')")
        db.execute("PRAGMA user_version = 0")
        db.commit()
        db.executescript("DROP TABLE empfaenger; ALTER TABLE neu RENAME TO empfaenger; DROP TABLE benutzer;")
        db.close()
        for _ in range(2):  # Der zweite Start darf nichts mehr verändern.
            speicher = Speicher(self.speicher.pfad, self.schluessel)
            (konto,) = speicher.alle_benutzer()
            self.assertEqual((konto.name, konto.admin), ("admin", True))
            self.assertEqual([e.id for e in speicher.empfaenger(benutzer_id=konto.id)], [eid])
            (e,) = speicher.empfaenger()
            self.assertEqual((e.imap_passwort, e.telegram_token), ("IMAPGEHEIM", "BOTGEHEIM"))
            self.assertNotIn(b"GEHEIM", self.dateiinhalt())
        self.assertIn("Familie", self.sende("/login", c=self.app.test_client(), name="admin", passwort=PASSWORT).text)
        regel = speicher.regel(eid, 0, "bericht")
        self.assertEqual((regel.meldung, regel.papierkorb, regel.bericht), (Meldung.STUMM, False, Berichtsinhalt.KURZ))

    def dateiinhalt(self):
        """Datenbank samt WAL, ohne die Schlüsseldatei."""
        return b"".join(p.read_bytes() for p in self.ordner.glob("t.db*"))

    def test_geheimnisse_nur_verschluesselt_gespeichert(self):
        eid = self.anlegen()
        self.speicher.empfaenger_aendern(eid, imap_passwort="NEUGEHEIM")
        self.assertIn(b"imap.example.com", self.dateiinhalt())
        self.assertNotIn(b"GEHEIM", self.dateiinhalt())
        self.assertNotIn("GEHEIM", repr(self.speicher.empfaenger()))
        self.assertEqual((self.ordner / "schluessel").stat().st_mode & 0o777, 0o600)

    def test_falscher_schluessel(self):
        eid = self.anlegen()
        self.assertTrue(self.speicher.schluessel_passt())
        fremd = Speicher(self.speicher.pfad, Schluessel.laden(self.ordner / "anderer"))
        self.assertFalse(fremd.schluessel_passt())
        self.assertRaises(SchluesselFehler, fremd.empfaenger)
        fremd.zugangsdaten_verwerfen()
        (e,) = fremd.empfaenger()
        self.assertEqual((e.id, e.aktiv, e.imap_passwort, e.telegram_token), (eid, False, "", ""))
        (self.ordner / "kaputt").write_text("kein Schlüssel")
        self.assertRaises(SchluesselFehler, Schluessel.laden, self.ordner / "kaputt")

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

    # --- Mehrere Benutzer ---

    def zweiter(self, name="Gast", **extra):
        """Legt als Administrator einen Benutzer an und meldet ihn an."""
        self.sende("/benutzer/", name=name, neu=PASSWORT, wiederholung=PASSWORT, **extra)
        c = self.app.test_client()
        self.sende("/login", c=c, name=name, passwort=PASSWORT)
        return self.speicher.benutzer_mit_namen(name), c

    def test_benutzer_sehen_nur_eigenes(self):
        eid = self.anlegen()
        box, _ = self.speicher.box_gesehen(eid, geraet("b"))
        _, gast = self.zweiter()
        self.assertIn("Noch kein Empfänger", gast.get("/").text)
        for pfad in ("", "/mails", "/bearbeiten", f"?box={box}"):
            self.assertEqual(gast.get(f"/empfaenger/{eid}{pfad}").status_code, 404, pfad)
        for pfad in ("bearbeiten", "regeln", "nachholen", "loeschen"):
            antwort = self.sende(f"/empfaenger/{eid}/{pfad}", c=gast, **{**FORMULAR, "name": "Gekapert"})
            self.assertEqual(antwort.status_code, 404, pfad)
        for pfad in ("postfach", "chats", "telegram"):
            daten = {**FORMULAR, "id": eid, "imap_passwort": "", "telegram_token": ""}
            self.assertEqual(self.sende(f"/pruefen/{pfad}", c=gast, **daten).status_code, 404)
        self.assertEqual((self.geprueft, self.dienst.nachgeholt), ([], None))
        self.sende("/empfaenger/neu", c=gast, **{**FORMULAR, "name": "Gastbox"})
        self.assertNotIn("Gastbox", self.c.get("/").text)
        self.assertNotIn("Familie", gast.get("/").text)
        self.assertEqual({e.name for e in self.speicher.empfaenger()}, {"Familie", "Gastbox"})
        # Fremde Box über den eigenen Empfänger ansprechen
        eigener = next(e.id for e in self.speicher.empfaenger() if e.name == "Gastbox")
        self.assertEqual(self.sende(f"/empfaenger/{eigener}/regeln", c=gast, box=box).status_code, 404)

    def test_nur_administratoren_verwalten_benutzer(self):
        self.einrichten()
        gast, c = self.zweiter()
        chef = self.speicher.benutzer_mit_namen("Chef")
        self.assertEqual(c.get("/benutzer/").status_code, 403)
        self.assertNotIn('href="/benutzer/"', c.get("/").text)
        neu = {"name": "x", "neu": PASSWORT, "wiederholung": PASSWORT, "admin": "on"}
        for pfad in ("", f"{chef.id}/passwort", f"{chef.id}/loeschen"):
            self.assertEqual(self.sende(f"/benutzer/{pfad}", c=c, **neu).status_code, 403, pfad)
        self.assertEqual(set(self.speicher.alle_benutzer()), {chef, gast})
        self.assertFalse(gast.admin)

    def test_benutzer_verwalten(self):
        self.einrichten()
        gast, c = self.zweiter()
        self.sende("/empfaenger/neu", c=c, **FORMULAR)
        doppelt = {"name": "gast", "neu": PASSWORT, "wiederholung": PASSWORT}
        self.assertIn("gibt es schon", self.sende("/benutzer/", **doppelt).text)
        self.sende(f"/benutzer/{gast.id}/passwort", neu="noch-ein-passwort", wiederholung="noch-ein-passwort")
        self.assertEqual(c.get("/").status_code, 302)
        self.assertIn("Familie", self.sende("/login", c=c, name="Gast", passwort="noch-ein-passwort").text)
        # Über das neue Passwort darf niemand an die Zugangsdaten des Benutzers kommen.
        (e,) = self.speicher.empfaenger()
        self.assertEqual((e.aktiv, e.imap_passwort, e.telegram_token), (False, "", ""))
        leer = {**FORMULAR, "imap_passwort": "", "telegram_token": ""}
        self.assertIn("Passwort fehlt", self.sende(f"/empfaenger/{e.id}/bearbeiten", c=c, **leer).text)
        # Ein Export ohne Geheimnisse bleibt importierbar und überschreibt vorhandene nicht.
        antwort = self.sende("/sicherung/export", c=c, passwort="noch-ein-passwort")
        self.sende(f"/empfaenger/{e.id}/bearbeiten", c=c, **FORMULAR)
        self.sende("/sicherung/import", c=c, passwort="noch-ein-passwort", datei=(io.BytesIO(antwort.data), "x"))
        (e,) = self.speicher.empfaenger()
        self.assertEqual((e.aktiv, e.imap_passwort), (False, "IMAPGEHEIM"))
        self.sende(f"/benutzer/{gast.id}/loeschen")
        self.assertEqual((c.get("/").status_code, self.speicher.empfaenger()), (302, []))
        chef = self.speicher.benutzer_mit_namen("Chef")
        self.assertEqual(self.sende(f"/benutzer/{chef.id}/loeschen").status_code, 404)
        _, zweiter_chef = self.zweiter("Vize", admin="on")
        self.assertEqual(zweiter_chef.get("/benutzer/").status_code, 200)

    # --- Export und Import ---

    def importiere(self, inhalt, c=None, passwort=PASSWORT):
        """Verschlüsselt die Empfängerliste wie der Export, damit Tests sie verändern können."""
        if not isinstance(inhalt, bytes):
            if "empfaenger" in inhalt:
                klar = json.dumps(inhalt["empfaenger"]).encode()
                inhalt = {**inhalt, **mit_passwort_verschluesseln(klar, PASSWORT)}
            inhalt = json.dumps(inhalt).encode()
        return self.sende("/sicherung/import", c=c, passwort=passwort, datei=(io.BytesIO(inhalt), "x.json")).text

    def exportiere(self, c=None):
        antwort = self.sende("/sicherung/export", c=c, passwort=PASSWORT)
        self.assertIn("attachment", antwort.headers["Content-Disposition"])
        self.assertNotIn("imap", antwort.text)
        kopf = antwort.json
        klar = json.loads(mit_passwort_entschluesseln(kopf, PASSWORT))
        return {"format": kopf["format"], "version": kopf["version"], "empfaenger": klar}

    def test_export_nur_mit_passwort(self):
        self.anlegen()
        for _ in range(MAX_FEHLVERSUCHE):
            antwort = self.sende("/sicherung/export", passwort="falsch")
            self.assertIn("Passwort ist falsch", antwort.text)
            self.assertNotIn("GEHEIM", antwort.text)
        self.assertIn("Zu viele", self.sende("/sicherung/export", passwort=PASSWORT).text)
        self.assertEqual(self.c.get("/sicherung/export").status_code, 405)

    def test_export_und_import_ergeben_dasselbe(self):
        eid = self.anlegen()
        box, _ = self.speicher.box_gesehen(eid, geraet("b"))
        self.speicher.box_umbenennen(box, "Büro")
        self.speicher.regel_setzen(eid, "bericht", papierkorb=False, bericht=Berichtsinhalt.ALLES, protokoll=True)
        self.speicher.regel_setzen(eid, "anruf", box, meldung=Meldung.STUMM)
        daten = self.exportiere()
        self.assertEqual(daten["empfaenger"][0]["imap_passwort"], "IMAPGEHEIM")

        # Bei einem anderen Benutzer entsteht eine eigenständige Kopie.
        _, gast = self.zweiter()
        self.assertEqual(self.exportiere(gast)["empfaenger"], [])
        self.assertIn("1 Empfänger neu, 0 aktualisiert", self.importiere(daten, gast))
        self.assertEqual(self.exportiere(gast)["empfaenger"], daten["empfaenger"])

        # Beim selben Benutzer wird der vorhandene zurückgesetzt, sein Lesestand bleibt.
        self.speicher.lesestand_neu(eid, 1, 77)
        self.speicher.empfaenger_aendern(eid, name="Anders", telegram_chat_id="1")
        self.speicher.regel_setzen(eid, "anruf", box, meldung=Meldung.AUS)
        self.speicher.regel_setzen(eid, "vpn", meldung=Meldung.AUS)
        self.assertIn("0 Empfänger neu, 1 aktualisiert", self.importiere(daten))
        self.assertEqual(self.exportiere()["empfaenger"], daten["empfaenger"])
        self.assertEqual(self.speicher.lesestand(eid), (1, 77))

    def test_import_ordnet_gleiche_postfaecher_nach_namen_zu(self):
        eid = self.anlegen()
        daten = self.exportiere()
        daten["empfaenger"].insert(0, daten["empfaenger"][0] | {"name": "Andere", "telegram_chat_id": "7"})
        self.assertIn("1 Empfänger neu, 1 aktualisiert", self.importiere(daten))
        namen = {e.id: (e.name, e.telegram_chat_id) for e in self.speicher.empfaenger()}
        self.assertEqual(namen.pop(eid), ("Familie", "42"))
        self.assertEqual(list(namen.values()), [("Andere", "7")])

    def test_import_lehnt_fehlerhaftes_vollstaendig_ab(self):
        self.anlegen()
        gut = self.exportiere()
        e = gut["empfaenger"][0]
        vorher = self.speicher.empfaenger()
        falsche = (
            {"imap_port": "993"}, {"imap_port": 0}, {"imap_port": True}, {"aktiv": 1}, {"name": ""}, {"name": None},
            {"imap_host": "x" * 501}, {"regeln": None}, {"regeln": [{"typ": "gibtsnicht"}]}, {"boxen": [1]},
            {"regeln": [{"typ": "anruf", "meldung": "laut"}]}, {"boxen": [{"absender": "a", "regeln": []}]},
        )  # fmt: skip
        for f in falsche:
            schlecht = gut | {"empfaenger": [e | {"name": "Neu", "imap_host": "neu"}, e | f]}
            self.assertIn("Nichts importiert", self.importiere(schlecht), f)
        for f in (b"", b"\xff\xfe", b"[" * 200_000, [], {}, gut | {"version": 1}, gut | {"empfaenger": {}}):
            self.assertIn("Nichts importiert", self.importiere(f))
        ohne = {k: v for k, v in gut.items() if k != "empfaenger"}
        for f in ({}, {"salz": "ä", "daten": "x"}, {"salz": 1, "daten": 2}, {"salz": "AAAA", "daten": "x"}):
            self.assertIn("Passwort passt nicht", self.importiere(ohne | f), f)
        self.assertIn("Passwort passt nicht", self.importiere(gut, passwort="falsches-passwort"))
        self.assertIn("Bitte eine Datei", self.sende("/sicherung/import").text)
        self.app.config["MAX_CONTENT_LENGTH"] = 1000
        self.assertIn("zu groß", self.importiere(b" " * 2000))
        self.assertEqual(self.speicher.empfaenger(), vorher)


if __name__ == "__main__":
    unittest.main()
