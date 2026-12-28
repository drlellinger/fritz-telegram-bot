import re
import unittest
from email.message import EmailMessage
from html import escape, unescape
from pathlib import Path

from fritzbot.darstellung import MAX_ZEICHEN, ereignisprotokoll, formatiere, formatiere_alle
from fritzbot.mail import Berichtsinhalt, Hersteller, Typ, erkenne, lese_nachricht, parse

VORLAGEN = sorted((Path(__file__).parent.parent / "vorlagen").glob("*.eml"))


def tabelle(*zeilen, kopf=None):
    html = "<tr>" + "".join(f"<th>{k}</th>" for k in kopf) + "</tr>" if kopf else ""
    for z in zeilen:
        html += "<tr>" + "".join(f"<td>{escape(c)}</td>" for c in z) + "</tr>"
    return f"<table>{html}</table>"


def mail(betreff, *tabellen, absender="box-eins.example.local", message_id="<1.mmailer2@fritz.box>"):
    m = EmailMessage()
    m["From"] = f'"{absender}" <box@example.com>'
    m["Subject"] = betreff
    m["Message-ID"] = message_id
    innen = "".join(f"<tr><td>{t}</td></tr>" for t in tabellen)
    m.set_content(f"<html><body><table>{innen}</table></body></html>", subtype="html")
    return lese_nachricht(m.as_bytes())


SPEEDPORT_FUSS = "Diese E-Mail wurde von Ihrem Speedport Smart 4R Typ A automatisch generiert."


def speedport(betreff, *tabellen):
    m = mail(
        betreff,
        *tabellen,
        tabelle((SPEEDPORT_FUSS,)),
        absender="Speedport Smart 4R Typ A",
        message_id="<1@example.com>",
    )
    m["Date"] = "Wed, 28 Oct 2026 13:09:55 +0100"
    return m


class Erkennung(unittest.TestCase):
    def test_fritzbox(self):
        self.assertEqual(erkenne(mail("Anruf von 1")), Hersteller.FRITZBOX)

    def test_normale_mail_trotz_passendem_betreff(self):
        for mid in ("<abc@mail.example.com>", "<1.mmailer2@fritz.box.example.com>"):
            self.assertIsNone(erkenne(mail("Anruf von Max", message_id=mid)))

    def test_ohne_message_id(self):
        self.assertIsNone(erkenne(lese_nachricht(b"Subject: Anruf von Max\r\n\r\nHallo")))

    def test_speedport_braucht_name_und_text(self):
        self.assertEqual(erkenne(speedport("Ein verpasster Anruf liegt vor")), Hersteller.SPEEDPORT)
        for name, fuss in (("Speedport Angebote", "Jetzt kaufen!"), ("Max", SPEEDPORT_FUSS)):
            m = mail("Neue Firmware verfügbar", tabelle((fuss,)), absender=name, message_id="<1@example.com>")
            self.assertIsNone(erkenne(m))


class Darstellung(unittest.TestCase):
    def test_anruf(self):
        m = parse(
            mail(
                "Anruf von Max Muster (030123456)",
                tabelle(
                    ("Anruf von:", "Max Muster (030123456)"),
                    ("für die Rufnummer:", "555"),
                    ("Datum:", "01.02.2026"),
                    ("Uhrzeit:", "10:11 Uhr"),
                ),
            )
        )
        self.assertEqual((m.typ, m.box), (Typ.ANRUF, "box-eins"))
        text = formatiere(m, "Zuhause")
        self.assertIn("<b>Max Muster</b> · <code>030123456</code>", text)
        self.assertIn("<b>Zuhause</b>", text)
        self.assertIn("#Zuhause", text)

    def test_html_wird_maskiert(self):
        text = formatiere(
            parse(
                mail(
                    "Anruf",
                    tabelle(("Anruf von:", "<b>A&B</b> (1)")),
                )
            )
        )
        self.assertNotIn("<b>A&B", text)

    def test_internet_adresse(self):
        m = parse(
            mail(
                "Internet-Adresse: 192.0.2.1, 2001:db8::1",
                tabelle(("Ihre FRITZ!Box 7530 [x] hat folgende Internet-Adressen erhalten:",), ("IPv4:", "192.0.2.1")),
            )
        )
        self.assertEqual(m.modell, "7530")
        self.assertIn("IPv4: <code>192.0.2.1</code>\nIPv6: <code>2001:db8::1</code>", formatiere(m))

    def test_portfreigaben(self):
        m = parse(
            mail(
                "Änderungsnotiz - Portfreigaben",
                tabelle(("Neue Portfreigaben",)),
                tabelle(
                    ("01.02.2026", "TCP", "443", "server (192.0.2.5)", "8443"),
                    kopf=("Datum", "Protokoll", "Port", "an Computer", "an Port"),
                ),
            )
        )
        self.assertIn("TCP <code>443</code> → server (192.0.2.5), Port 8443", formatiere(m))

    def test_aenderung_zeigt_alten_und_neuen_wert(self):
        tabellen = (
            tabelle(("Thema",)),
            tabelle(("Der Empfänger wurde geändert.",)),
            tabelle(("Empfänger (alt):", "alt@example.com"), ("Empfänger (neu):", "neu@example.com")),
            tabelle(
                (
                    "Diese Änderung erfolgte am 01.02.2026 um 10:11 Uhr von Ihrem Heimnetzgerät "
                    "laptop (IP-Adresse 192.0.2.7).",
                )
            ),
            tabelle(
                ("Diese Mitteilung dient Ihrer Kontrolle, ob diese Änderung beabsichtigt war.",), kopf=("Hinweis:",)
            ),
        )
        for betreff, typ in (("Push Service", Typ.PUSH_SERVICE), ("Etwas Neues", Typ.AENDERUNG)):
            m = parse(mail(f"Änderungsnotiz - {betreff}", *tabellen))
            self.assertEqual(m.typ, typ)
            text = formatiere(m)
            for teil in (
                "Der Empfänger wurde geändert.",
                "Empfänger (alt): <b>alt@example.com</b>",
                "Empfänger (neu): <b>neu@example.com</b>",
                "🕑 01.02.2026 10:11 Uhr · von laptop (192.0.2.7)",
                "Bitte prüfen, ob das beabsichtigt war.",
            ):
                self.assertIn(teil, text)
            self.assertNotIn("Diese Mitteilung dient", text)

    def bericht(self, anrufe=2, geraete=2):
        return parse(
            mail(
                "FRITZ!Box-Info: Nutzungs- und Verbindungsdaten vom 01.02.2026 bis 07.02.2026",
                tabelle(
                    *[
                        ("=|" if i % 2 else "<|", "01.02.2026 10:00", f"Max <{i}>", f"030{i}", "Flur", "5", "3 Min")
                        for i in range(anrufe)
                    ],
                    kopf=("", "Datum", "Name", "Rufnummer", "Nebenstelle", "Eigene Rufnummer", "Dauer"),
                ),
                tabelle(
                    *[(f"geraet-{i}", "", "WLAN", "") for i in range(geraete)],
                    kopf=("Name", "IP-Adresse", "Verbindungsart", "Update"),
                ),
            )
        )

    def test_bericht_umfang(self):
        m = self.bericht()
        for umfang, anruf, geraet in (
            (Berichtsinhalt.KURZ, False, False),
            (Berichtsinhalt.ANRUFE, True, False),
            (Berichtsinhalt.GERAETE, False, True),
            (Berichtsinhalt.ALLES, True, True),
        ):
            [text] = formatiere_alle(m, bericht=umfang)
            self.assertIn("📈 <b>Bericht</b> 01.02.2026 – 07.02.2026\n\n", text)
            self.assertIn("Anrufe: 2 (1 eingehend, 1 verpasst)", text)
            self.assertIn("Geräte im Heimnetz: 2", text)
            self.assertEqual(
                ("❌ 01.02.2026 10:00 Max &lt;1&gt; · <code>0301</code> · 3 Min" in text, "• geraet-1 · WLAN" in text),
                (anruf, geraet),
            )

    def test_gesamtbericht_mit_protokoll(self):
        m = parse(
            mail(
                "FRITZ!Box-Info: Nutzungs- und Verbindungsdaten vom 01.02.2026 01:01:10 Uhr "
                "bis 08.02.2026 15:14:32 Uhr",
                tabelle(("Ihre gesamte FRITZ!Box Verbindungsübersicht",)),
                tabelle(
                    ("", "(hh:mm)", "gesamt", "gesendet", "empfangen", "Anzahl"),
                    ("Gestern", "24:00", "5 GB", "1 GB", "4 GB", "0"),
                    ("Vormonat", "720:00", "9 GB", "1 GB", "8 GB", "0"),
                    kopf=("Zeitraum", "Online-Zeit", "Datenvolumen", "Verbindungen"),
                ),
                tabelle(("1", "x", "DSL"), kopf=("Nr.", "Datum", "Ereignis")),
                tabelle(*[(f"01.02.26 10:00:{i:02}", f"Gerät <{i}>") for i in range(50)], kopf=("Datum", "Ereignis")),
            )
        )
        text = formatiere(m)
        for teil in ("🌐 Gestern: 24:00 h · <b>5 GB</b>", "🌐 Vormonat: 720:00 h · <b>9 GB</b>", "📋 Ereignisse: 50"):
            self.assertIn(teil, text)
        self.assertNotIn("Gerät", text)
        name, inhalt = ereignisprotokoll(m, "Büro / Keller")
        self.assertEqual(name, "Ereignisse_Büro_Keller_2026-02-01_2026-02-08.txt")
        zeilen = inhalt.decode("utf-8-sig").splitlines()
        self.assertEqual((len(zeilen), zeilen[4]), (54, "01.02.26 10:00:00  Gerät <0>"))
        self.assertIsNone(ereignisprotokoll(self.bericht()))

    def test_berichtszeitraum(self):
        for zusatz, erwartet in (
            ("vom 01.02.2026 bis 07.02.2026", "01.02.2026 – 07.02.2026"),
            ("vom 01.02.2026 01:01:10 Uhr bis 08.02.2026 15:14:32 Uhr", "01.02.2026 01:01 – 08.02.2026 15:14"),
            ("vom 01.02.2026", "01.02.2026"),
        ):
            m = parse(mail(f"FRITZ!Box-Info: Nutzungs- und Verbindungsdaten {zusatz}", tabelle(("Text.",))))
            self.assertIn(f"📈 <b>Bericht</b> {erwartet}\n", formatiere(m))

    def test_langer_bericht_wird_vollstaendig_aufgeteilt(self):
        teile = formatiere_alle(self.bericht(200, 100), "Büro", Berichtsinhalt.ALLES)
        self.assertGreater(len(teile), 2)
        for teil in teile:
            self.assertLessEqual(len(unescape(re.sub(r"<[^>]+>", "", teil))), MAX_ZEICHEN)
            self.assertIn("Büro", teil)
        gesamt = "\n".join(teile)
        self.assertEqual((gesamt.count("Max &lt;"), gesamt.count("• geraet-")), (200, 100))

    def test_unbekannter_typ_behaelt_inhalt(self):
        m = parse(mail("Etwas ganz Neues", tabelle(("Hier steht etwas Wichtiges.",))))
        self.assertEqual(m.typ, Typ.SONSTIGES)
        self.assertIn("Hier steht etwas Wichtiges.", formatiere(m))

    def test_lange_nachricht_bleibt_gueltig(self):
        zeilen = [(f"0{i}", "<&>" * 300) for i in range(50)]
        abschnitte = [
            t for i in range(5) for t in (tabelle((f"Thema {i}",)), tabelle(*zeilen, kopf=("Datum", "Ereignis")))
        ]
        text = formatiere(parse(mail("Änderungsnotiz - Neu", *abschnitte)))
        self.assertLessEqual(len(re.sub(r"<[^>]+>|&\w+;", "x", text)), MAX_ZEICHEN)
        self.assertEqual(text.count("<b>"), text.count("</b>"))
        self.assertTrue(text.endswith("#box_eins"))


class Speedport(unittest.TestCase):
    def pruefe(self, typ, nachricht, *teile):
        m = parse(nachricht)
        self.assertEqual((m.typ, m.hersteller), (typ, Hersteller.SPEEDPORT))
        text = formatiere(m)
        for teil in ("🏠 <b>Speedport Smart 4R Typ A</b>", *teile):
            self.assertIn(teil, text)
        self.assertNotIn("automatisch generiert", text)

    def test_verpasster_anruf(self):
        felder = (
            ("Angerufene Nummer:", "+49305"),
            ("Datum:", "01.02.2026"),
            ("Uhrzeit:", "10:11:12"),
            ("Name:", "Muster,Max"),
            ("Nummer:", "030123"),
        )
        self.pruefe(
            Typ.VERPASSTER_ANRUF,
            speedport("Ein verpasster Anruf liegt vor", tabelle(*felder)),
            "<b>Muster, Max</b> · <code>030123</code>",
            "🕑 01.02.2026 10:11:12 Uhr",
            "an <code>+49305</code>",
        )

    def test_anmeldung(self):
        for art, teil in (("erfolgreiche", "✅ Erfolgreich"), ("fehlgeschlagene", "❌ Fehlgeschlagen")):
            satz = tabelle((f"Ihr Speedport hat eine {art} Anmeldung an der Konfigurationsoberfläche festgestellt.",))
            self.pruefe(
                Typ.ANMELDUNG,
                speedport("Der Speedport meldet ein sicherheitsrelevantes Ereignis", satz),
                teil,
                "🕑 28.10.2026 13:09 Uhr",
            )

    def test_vpn(self):
        felder = tabelle(
            ("Datum:", "01.02.2026"),
            ("Uhrzeit:", "10:11"),
            ("Benutzername:", "max"),
            ("Öffentliche IP Adresse:", "192.0.2.1"),
        )
        for betreff, teil in (
            ("Eine VPN Sitzung zur Ihrem Speedport wurde erfolgreich aufgebaut.", "🟢 aufgebaut"),
            ("Die bestehende VPN Sitzung zur Ihrem Speedport wurde erfolgreich abgebaut.", "🔴 abgebaut"),
        ):
            self.pruefe(Typ.VPN, speedport(betreff, felder), teil, "👤 <b>max</b>", "<code>192.0.2.1</code>")

    def test_firmware(self):
        version = tabelle(("Neue Firmware Version: 0101.5",))
        self.pruefe(
            Typ.FIRMWARE_VERFUEGBAR,
            speedport("Neue Firmware verfügbar", version),
            "Version <b>0101.5</b>",
            "Installation",
        )
        self.pruefe(
            Typ.FIRMWARE_INSTALLIERT, speedport("Neue Firmware wurde installiert", version), "Version <b>0101.5</b>"
        )


@unittest.skipUnless(VORLAGEN, "vorlagen/ ist nicht im Repository enthalten")
class EchteVorlagen(unittest.TestCase):
    def test_alle(self):
        for pfad in VORLAGEN:
            with self.subTest(pfad.name):
                n = lese_nachricht(pfad.read_bytes())
                self.assertIsNotNone(erkenne(n))
                m = parse(n)
                self.assertNotEqual(m.typ, Typ.SONSTIGES)
                self.assertLessEqual(len(formatiere(m)), MAX_ZEICHEN)
                if m.typ is Typ.ANRUFBEANTWORTER:
                    self.assertEqual(m.anhaenge[0].daten[:4], b"RIFF")


if __name__ == "__main__":
    unittest.main()
