"""Erkennt Mails von Fritzboxen und Speedports und liest ihren Inhalt aus."""

import re
from dataclasses import dataclass, field
from datetime import datetime
from email import message_from_bytes, policy
from email.message import EmailMessage
from email.utils import parseaddr
from enum import StrEnum

from .html_tabellen import Tabelle, lese_tabellen


class Hersteller(StrEnum):
    FRITZBOX = "fritzbox"
    SPEEDPORT = "speedport"


class Typ(StrEnum):
    ANRUF = "anruf"
    ANRUFBEANTWORTER = "anrufbeantworter"
    HEIMNETZ = "heimnetz"
    PORTFREIGABEN = "portfreigaben"
    UPDATE_GESTARTET = "update_gestartet"
    PUSH_SERVICE = "push_service"
    AENDERUNG = "aenderung"
    INTERNET_ADRESSE = "internet_adresse"
    FRITZOS_AKTUALISIERT = "fritzos_aktualisiert"
    GASTZUGANG = "gastzugang"
    BERICHT = "bericht"
    VERPASSTER_ANRUF = "verpasster_anruf"
    ANMELDUNG = "anmeldung"
    VPN = "vpn"
    FIRMWARE_VERFUEGBAR = "firmware_verfuegbar"
    FIRMWARE_INSTALLIERT = "firmware_installiert"
    SONSTIGES = "sonstiges"


_NUR_SPEEDPORT = {
    Typ.VERPASSTER_ANRUF,
    Typ.ANMELDUNG,
    Typ.VPN,
    Typ.FIRMWARE_VERFUEGBAR,
    Typ.FIRMWARE_INSTALLIERT,
}


def typen(hersteller: Hersteller) -> list[Typ]:
    """Nachrichtentypen, die Geräte dieses Herstellers verschicken."""
    speedport = hersteller is Hersteller.SPEEDPORT
    return [t for t in Typ if t is Typ.SONSTIGES or (t in _NUR_SPEEDPORT) == speedport]


class Berichtsinhalt(StrEnum):
    """Welche Listen des Berichts vollständig statt nur als Anzahl erscheinen."""

    KURZ = "kurz"
    ANRUFE = "anrufe"
    GERAETE = "geraete"
    ALLES = "alles"


@dataclass
class Abschnitt:
    titel: str
    texte: list[str] = field(default_factory=list)
    tabellen: list[Tabelle] = field(default_factory=list)


@dataclass
class Anhang:
    name: str
    mime_typ: str
    daten: bytes


@dataclass
class RouterMail:
    typ: Typ
    box: str
    absender: str
    modell: str | None
    betreff: str
    hersteller: Hersteller = Hersteller.FRITZBOX
    zeit: datetime | None = None
    abschnitte: list[Abschnitt] = field(default_factory=list)
    felder: dict[str, str] = field(default_factory=dict)
    anhaenge: list[Anhang] = field(default_factory=list)

    def abschnitt(self, titel: str) -> Abschnitt | None:
        return next((a for a in self.abschnitte if a.titel == titel), None)

    def tabelle(self, *spalten: str) -> list[dict[str, str]]:
        """Zeilen der ersten Tabelle, die alle genannten Spalten enthält."""
        for abschnitt in self.abschnitte:
            for tabelle in abschnitt.tabellen:
                if tabelle.kopf and set(spalten) <= set(tabelle.kopf):
                    return tabelle.als_dicts()
        return []


MAX_UEBERSCHRIFT = 80
_MESSAGE_ID = re.compile(r"<[^<>@\s]*\.mmailer\d+@fritz\.box>", re.IGNORECASE)
_MODELL = re.compile(r"FRITZ!Box (\d{4}(?: (?:Cable|AX|LTE|Fiber|Pro|5G|v\d))*)")
_FUSSZEILEN = (
    "Sollten Sie diese E-Mail nicht weiter erhalten",
    "Wenn Sie keine Änderungsnotizen mehr erhalten",
    "Diese E-Mail wurde von Ihrer",
    "Diese E-Mail wurde Ihnen von Ihrer",
    "Diese E-Mail wird nach jedem Update",
    "Diese E-Mail wurde von Ihrem Speedport",
)


def lese_nachricht(roh: bytes) -> EmailMessage:
    return message_from_bytes(roh, policy=policy.default)


def hersteller_aus_kopf(message_id: str, absendername: str) -> Hersteller | None:
    """Vorauswahl anhand der Kopfzeilen, ohne die Mail zu laden.

    Fritzboxen vergeben Message-IDs der Form <123.mmailer456@fritz.box>. Speedports haben nur
    den Absendernamen, deshalb prüft erkenne() bei ihnen zusätzlich den Text.

    Header sind fälschbar: Das ist eine Zuordnung, kein Schutz vor Absendern,
    die gezielt einen Router nachahmen.
    """
    if _MESSAGE_ID.fullmatch(message_id.strip()):
        return Hersteller.FRITZBOX
    if re.match(r"Speedport\b", absendername):
        return Hersteller.SPEEDPORT
    return None


def erkenne(nachricht: EmailMessage) -> Hersteller | None:
    """Hersteller des Routers, None für alle anderen Mails."""
    name, _ = parseaddr(str(nachricht.get("From", "")))
    hersteller = hersteller_aus_kopf(str(nachricht.get("Message-ID", "")), name)
    if hersteller is Hersteller.SPEEDPORT:
        text = " ".join((_text(nachricht, "html") or _text(nachricht, "plain")).split())
        if not re.search(r"wurde von Ihrem Speedport\b.{0,80} automatisch generiert", text):
            return None
    return hersteller


def _zeit(nachricht: EmailMessage) -> datetime | None:
    return getattr(nachricht.get("Date"), "datetime", None)


# Der erste Treffer zählt. Portfreigaben zuerst: Bei mehreren Themen gilt das wichtigste.
_BETREFFE = [
    (re.compile(muster), typ)
    for muster, typ in (
        (r"Anruf von ", Typ.ANRUF),
        (r"Nachricht von ", Typ.ANRUFBEANTWORTER),
        (r"Internet-Adresse", Typ.INTERNET_ADRESSE),
        (r"WLAN-Gastzugang", Typ.GASTZUGANG),
        (r"FRITZ!Box-Info", Typ.BERICHT),
        (r"FRITZ!OS auf .+ aktualisiert", Typ.FRITZOS_AKTUALISIERT),
        (r"Änderungsnotiz.*Portfreigabe", Typ.PORTFREIGABEN),
        (r"Änderungsnotiz.*Push Service", Typ.PUSH_SERVICE),
        (r"Änderungsnotiz.*Update gestartet", Typ.UPDATE_GESTARTET),
        (r"Änderungsnotiz.*Heimnetz", Typ.HEIMNETZ),
        (r"Änderungsnotiz", Typ.AENDERUNG),
        (r"Ein verpasster Anruf", Typ.VERPASSTER_ANRUF),
        (r"Der Speedport meldet ein sicherheitsrelevantes Ereignis", Typ.ANMELDUNG),
        (r"(Eine|Die bestehende) VPN Sitzung", Typ.VPN),
        (r"Neue Firmware verfügbar", Typ.FIRMWARE_VERFUEGBAR),
        (r"Neue Firmware wurde installiert", Typ.FIRMWARE_INSTALLIERT),
    )
]


def _bestimme_typ(betreff: str) -> Typ:
    return next((typ for muster, typ in _BETREFFE if muster.match(betreff)), Typ.SONSTIGES)


def _box_name(name: str, adresse: str) -> str:
    # "otto.example.local" -> "otto", frei vergebene Namen bleiben erhalten.
    if name and " " not in name:
        name = name.split(".")[0]
    return name or adresse or "FRITZ!Box"


def _ist_ueberschrift(text: str) -> bool:
    return len(text) <= MAX_UEBERSCHRIFT and not text.endswith((".", "!", ":"))


def _gliedere(tabellen: list[Tabelle]) -> tuple[list[Abschnitt], dict[str, str]]:
    abschnitte = [Abschnitt("")]
    felder: dict[str, str] = {}
    for tabelle in tabellen:
        text = tabelle.einzeltext
        if text is not None:
            if text.startswith(_FUSSZEILEN):
                continue
            if _ist_ueberschrift(text):
                abschnitte.append(Abschnitt(text))
            else:
                abschnitte[-1].texte.append(text)
        elif tabelle.kopf:
            abschnitte[-1].tabellen.append(tabelle)
        else:
            for zeile in tabelle.zeilen:
                if len(zeile) == 1:
                    abschnitte[-1].texte.append(zeile[0])
                elif zeile[0].endswith(":"):
                    felder.setdefault(zeile[0][:-1], " / ".join(z for z in zeile[1:] if z))
    return [a for a in abschnitte if a.titel or a.texte or a.tabellen], felder


def _text(nachricht: EmailMessage, art: str) -> str:
    teil = nachricht.get_body((art,))
    return teil.get_content() if teil else ""


def parse(nachricht: EmailMessage) -> RouterMail:
    betreff = " ".join(str(nachricht.get("Subject", "")).split())
    name, adresse = parseaddr(str(nachricht.get("From", "")))
    html = _text(nachricht, "html")
    tabellen = lese_tabellen(html) if html else []
    abschnitte, felder = _gliedere(tabellen)
    if not abschnitte:
        klartext = " ".join(_text(nachricht, "plain").split())
        if klartext:
            abschnitte = [Abschnitt("", [klartext])]

    zellen = (zelle for t in tabellen for zeile in t.zeilen for zelle in zeile)
    modell = next((t[1] for t in map(_MODELL.search, zellen) if t), None)

    return RouterMail(
        typ=_bestimme_typ(betreff),
        box=_box_name(name, adresse),
        # Boxen können sich Adresse oder Namen teilen, erst beides zusammen trennt sie.
        absender=f"{name} <{adresse}>".strip().lower(),
        modell=modell,
        betreff=betreff,
        hersteller=erkenne(nachricht) or Hersteller.FRITZBOX,
        zeit=_zeit(nachricht),
        abschnitte=abschnitte,
        felder=felder,
        anhaenge=[
            Anhang(a.get_filename() or "anhang", a.get_content_type(), a.get_payload(decode=True) or b"")
            for a in nachricht.iter_attachments()
        ],
    )
