"""Wandelt eine RouterMail in eine Telegram-Nachricht (parse_mode=HTML) um."""

import re
from html import escape, unescape

from .mail import Berichtsinhalt, RouterMail, Typ

MAX_ZEICHEN = 4096
MAX_ZEILEN = 15
# Zeitraum, Dauer, gesamt, gesendet, empfangen, Verbindungen
ZAEHLERSPALTEN = 6


def _fett(text: str) -> str:
    return f"<b>{escape(text, quote=False)}</b>"


def _code(text: str) -> str:
    return f"<code>{escape(text, quote=False)}</code>"


def _e(text: str) -> str:
    return escape(text, quote=False)


def _kuerze(text: str, laenge: int) -> str:
    return text if len(text) <= laenge else text[: laenge - 1].rstrip() + "…"


def _liste(zeilen: list[str]) -> list[str]:
    rest = len(zeilen) - MAX_ZEILEN
    return zeilen[:MAX_ZEILEN] + ([f"… und {rest} weitere"] if rest > 0 else [])


def _anrufer(text: str) -> str:
    treffer = re.fullmatch(r"(.*?)\s*\(([^()]*)\)", text)
    if not treffer:
        return _fett(text or "Unbekannt")
    name, nummer = treffer.groups()
    if name in ("", "unbekannt"):
        return f"Unbekannt · {_code(nummer)}"
    return f"{_fett(name)} · {_code(nummer)}"


def _anruf(m: RouterMail) -> list[str]:
    zeilen = [_anrufer(m.felder.get("Anruf von", ""))]
    zeit = " ".join(filter(None, (m.felder.get("Datum"), m.felder.get("Uhrzeit"))))
    if zeit:
        zeilen.append(f"🕑 {_e(zeit)}")
    if dauer := m.felder.get("Aufnahmelänge"):
        zeilen.append(f"⏱ {_e(dauer)} min")
    if ziel := m.felder.get("für die Rufnummer"):
        zeilen.append(f"📱 an {_code(ziel)}")
    return zeilen


def _heimnetz(m: RouterMail) -> list[str]:
    geraete = m.tabelle("Name", "MAC-Adresse")
    if not geraete:
        return _allgemein(m)
    zeilen = ["Neu verbunden:"]
    return zeilen + _liste(
        [
            f"• {_fett(g['Name'])} ({_e(g.get('Verbindungsart') or '?')})\n"
            f"   {_code(g.get('IP-Adresse', ''))} · {_code(g['MAC-Adresse'])}"
            for g in geraete
        ]
    )


def _portfreigaben(m: RouterMail) -> list[str]:
    ports = m.tabelle("Protokoll", "Port", "an Computer")
    if not ports:
        return _allgemein(m)
    zeilen = ["Aus dem Internet erreichbar:"]
    zeilen += _liste(
        [
            f"• {_e(p['Protokoll'])} {_code(p['Port'])} → {_e(p['an Computer'])}, Port {_e(p.get('an Port', '?'))}"
            for p in ports
        ]
    )
    return [*zeilen, "", "Bitte prüfen, ob das beabsichtigt war."]


def _update_gestartet(m: RouterMail) -> list[str]:
    abschnitt = m.abschnitt("FRITZ!OS-Update gestartet")
    if not abschnitt or not abschnitt.texte:
        return _allgemein(m)
    zeilen = [_e(abschnitt.texte[0])]
    if ereignisse := m.tabelle("Datum", "Ereignis"):
        zeilen.append(f"Beim Neustart gelöschte Ereignisse: {len(ereignisse)}")
    return zeilen


def _internet_adresse(m: RouterMail) -> list[str]:
    adressen = [a.strip() for a in m.betreff.partition(":")[2].split(",") if a.strip()]
    if not adressen:
        return _allgemein(m)
    return [f"{'IPv6' if ':' in a else 'IPv4'}: {_code(a)}" for a in adressen]


def _fritzos(m: RouterMail) -> list[str]:
    def version(feld: str) -> str:
        return m.felder.get(feld, "?").removeprefix("FRITZ!OS-Version ")

    return [f"{_e(version('Bisher verwendet'))} → {_fett(version('Jetzt installiert'))}"]


def _gastzugang(m: RouterMail) -> list[str]:
    ereignisse = m.tabelle("Datum", "Ereignis")
    if not ereignisse:
        return _allgemein(m)
    zeilen = []
    for e in ereignisse:
        text = e["Ereignis"]
        if "abgemeldet" in text:
            aktion = "🔴 abgemeldet"
        elif "angemeldet" in text:
            aktion = "🟢 angemeldet"
        else:
            zeilen.append(f"• {_e(e['Datum'])} {_e(_kuerze(text, 200))}")
            continue
        treffer = re.search(r", ([^,]+), IP ([^,]+), MAC ([0-9A-F:]{17})", text)
        geraet = ""
        if treffer:
            name, _, mac = treffer.groups()
            geraet = f" · {_e(name)}" if name != "---" else f" · {_code(mac)}"
        zeilen.append(f"{_e(e['Datum'])} {aktion}{geraet}")
    return _liste(zeilen)


def _verpasster_anruf(m: RouterMail) -> list[str]:
    # Das Telefonbuch liefert "Nachname,Vorname" ohne Leerzeichen.
    name = re.sub(r",\s*", ", ", m.felder.get("Name", ""))
    nummer = m.felder.get("Nummer", "")
    zeilen = [" · ".join(filter(None, (_fett(name) if name else "Unbekannt", _code(nummer) if nummer else "")))]
    zeilen += _zeitpunkt(m)
    if ziel := m.felder.get("Angerufene Nummer"):
        zeilen.append(f"📱 an {_code(ziel)}")
    return zeilen


def _zeitpunkt(m: RouterMail) -> list[str]:
    """Zeitpunkt aus dem Text der Mail, sonst der Versandzeitpunkt."""
    zeit = " ".join(filter(None, (m.felder.get("Datum"), m.felder.get("Uhrzeit"))))
    if not zeit and m.zeit:
        zeit = m.zeit.strftime("%d.%m.%Y %H:%M")
    return [f"🕑 {_e(zeit)} Uhr"] if zeit else []


def _anmeldung(m: RouterMail) -> list[str]:
    text = " ".join(t for a in m.abschnitte for t in a.texte)
    if "fehlgeschlagene Anmeldung" in text:
        ergebnis, hinweis = "❌ Fehlgeschlagen", "Warst du das nicht, prüfe Systemmeldungen und Gerätepasswort."
    elif "erfolgreiche Anmeldung" in text:
        ergebnis, hinweis = "✅ Erfolgreich", "Warst du das nicht, ändere sofort das Gerätepasswort."
    else:
        return _allgemein(m)
    return [_fett(ergebnis), *_zeitpunkt(m), "", hinweis]


def _vpn(m: RouterMail) -> list[str]:
    if "aufgebaut" in m.betreff:
        zeilen = ["🟢 aufgebaut"]
    elif "abgebaut" in m.betreff:
        zeilen = ["🔴 abgebaut"]
    else:
        return _allgemein(m)
    zeilen += _zeitpunkt(m)
    if benutzer := m.felder.get("Benutzername"):
        zeilen.append(f"👤 {_fett(benutzer)}")
    if adresse := m.felder.get("Öffentliche IP Adresse"):
        zeilen.append(f"🌍 {_code(adresse)}")
    return zeilen


def _firmware(m: RouterMail) -> list[str]:
    text = " ".join(t for a in m.abschnitte for t in (a.titel, *a.texte))
    version = re.search(r"Neue Firmware Version: (\S+)", text)
    if not version:
        return _allgemein(m)
    zeilen = [f"Version {_fett(version[1])}"]
    if m.typ is Typ.FIRMWARE_VERFUEGBAR:
        zeilen.append("Installation über die Benutzeroberfläche des Speedport.")
    return zeilen


_ZEITRAUM = {"täglich": "Gestern", "wöchentlich": "Letzte Woche", "monatlich": "Vormonat"}
_ANRUFSYMBOLE = {"<|": "eingehend", ">|": "ausgehend", "=|": "verpasst", "x|": "abgewiesen"}
_ANRUFBILDER = {"<|": "📥", ">|": "📤", "=|": "❌", "x|": "🚫"}


def _anrufzeile(a: dict[str, str]) -> str:
    name, nummer = a.get("Name", ""), a["Rufnummer"]
    teile = [_e(name) if name else "", _code(nummer) if nummer else "", _e(a.get("Dauer", ""))]
    return f"{_ANRUFBILDER.get(a.get('', ''), '•')} {_e(a.get('Datum', ''))} " + (
        " · ".join(filter(None, teile)) or "Unbekannt"
    )


def _geraetezeile(g: dict[str, str]) -> str:
    ip = g["IP-Adresse"]
    teile = [_e(g["Name"]) or "Unbenannt", _code(ip) if ip else "", _e(g["Verbindungsart"])]
    return "• " + " · ".join(filter(None, teile))


def _ereignisse(m: RouterMail) -> list[list[str]]:
    # Genau diese Spalten: Die DSL-Tabelle hat zusätzlich eine Nummer.
    return [z for a in m.abschnitte for t in a.tabellen if t.kopf == ["Datum", "Ereignis"] for z in t.zeilen]


def _zeitraum(m: RouterMail) -> list[str]:
    # Von Hand ausgelöste Berichte nennen zusätzlich Uhrzeiten.
    return re.findall(r"\b(?:vom|bis) (\d\d\.\d\d\.\d{4}(?: \d\d:\d\d)?)", m.betreff)


def ereignisprotokoll(m: RouterMail, anzeigename: str | None = None) -> tuple[str, bytes] | None:
    """Dateiname und Inhalt des Ereignisprotokolls, None ohne Ereignisse."""
    ereignisse = _ereignisse(m)
    if not ereignisse:
        return None
    name = anzeigename or m.box
    zeitraum = _zeitraum(m)
    zeilen = [
        f"Ereignisse {name}" + (f" (FRITZ!Box {m.modell})" if m.modell else ""),
        " – ".join(zeitraum),
        f"{len(ereignisse)} Einträge, neueste zuerst",
        "",
    ]
    zeilen += ["  ".join(z) for z in ereignisse]
    tage = ["-".join(reversed(z[:10].split("."))) for z in zeitraum]
    datei = re.sub(r"[^\w-]+", "_", "_".join(["Ereignisse", name, *tage])) + ".txt"
    # Mit BOM, sonst zeigt die Vorschau auf dem iPhone Umlaute falsch an.
    return datei, ("\n".join(zeilen) + "\n").encode("utf-8-sig")


def _online(m: RouterMail, gesucht: str | None) -> list[str]:
    zeilen = []
    zaehler = [
        z
        for a in m.abschnitte
        for t in a.tabellen
        if "Online-Zeit" in (t.kopf or [])
        for z in t.zeilen
        if len(z) >= ZAEHLERSPALTEN and z[0]
    ]
    for zeitraum, dauer, gesamt, gesendet, empfangen, verbindungen, *_ in zaehler:
        if gesucht is None:
            # Von Hand ausgelöste Berichte haben keinen passenden Zeitraum: alle Zähler zeigen.
            zeilen.append(f"🌐 {_e(zeitraum)}: {_e(dauer)} h · {_fett(gesamt)}")
        elif zeitraum == gesucht:
            zeilen += [
                f"🌐 Online: {_e(dauer)} h",
                f"📊 {_fett(gesamt)} (↓ {_e(empfangen)} · ↑ {_e(gesendet)})",
                f"🔌 Neue Verbindungen: {_e(verbindungen)}",
            ]
    return zeilen


def _datenrate(m: RouterMail) -> list[str]:
    match re.findall(r"(\d+) kbit/s", m.felder.get("Aktuelle Datenrate", "")):
        case [ab, auf]:
            return [f"⚡ ↓ {int(ab) / 1000:.0f} · ↑ {int(auf) / 1000:.0f} Mbit/s"]
    return []


def _anrufe(m: RouterMail, mit_liste: bool) -> list[str]:
    anrufe = m.tabelle("Rufnummer", "Nebenstelle")
    if not anrufe:
        return []
    arten = [_ANRUFSYMBOLE.get(a.get("", ""), "sonstige") for a in anrufe]
    details = ", ".join(f"{arten.count(a)} {a}" for a in dict.fromkeys(arten))
    zeilen = [f"📞 Anrufe: {len(anrufe)} ({details})"]
    return [*zeilen, *map(_anrufzeile, anrufe), ""] if mit_liste else zeilen


def _geraete(m: RouterMail, mit_liste: bool) -> list[str]:
    geraete = m.tabelle("Name", "IP-Adresse", "Verbindungsart")
    if not geraete:
        return []
    zeilen = [f"💻 Geräte im Heimnetz: {len(geraete)}"]
    return [*zeilen, *map(_geraetezeile, geraete), ""] if mit_liste else zeilen


def _systemstand(m: RouterMail) -> list[str]:
    felder = (("FRITZ!OS", "💿"), ("Letzter Neustart", "🔄"))
    return [f"{symbol} {feld}: {_e(m.felder[feld])}" for feld, symbol in felder if m.felder.get(feld)]


def _bericht(m: RouterMail, inhalt: Berichtsinhalt = Berichtsinhalt.KURZ) -> list[str]:
    titel = " ".join(a.titel for a in m.abschnitte)
    gesucht = next((z for wort, z in _ZEITRAUM.items() if wort in titel), None)
    ereignisse = _ereignisse(m)
    zeilen = [
        *_online(m, gesucht),
        *_datenrate(m),
        *_anrufe(m, inhalt in (Berichtsinhalt.ANRUFE, Berichtsinhalt.ALLES)),
        *_geraete(m, inhalt in (Berichtsinhalt.GERAETE, Berichtsinhalt.ALLES)),
        *([f"📋 Ereignisse: {len(ereignisse)}"] if ereignisse else []),
        *(_systemstand(m) if gesucht is None else []),
    ]
    while zeilen and not zeilen[-1]:
        zeilen.pop()
    return zeilen or _allgemein(m)


def _satz(text: str) -> str:
    """Fasst den Satz zu Zeitpunkt und Urheber einer Änderung zusammen."""
    treffer = re.fullmatch(r"Diese Änderung erfolgte am (\S+) um (\S+) Uhr(?: von (.+?))?\.?", text)
    if not treffer:
        return _e(_kuerze(text, 300))
    datum, uhrzeit, von = treffer.groups()
    zeile = f"🕑 {_e(datum)} {_e(uhrzeit)} Uhr"
    if von:
        von = von.removeprefix("Ihrem Heimnetzgerät ").replace("(IP-Adresse ", "(")
        zeile += f" · von {_e(_kuerze(von, 200))}"
    return zeile


def _push_service(m: RouterMail) -> list[str]:
    return _allgemein(m, mit_betreff=False)


def _allgemein(m: RouterMail, mit_betreff: bool = True) -> list[str]:
    """Rückfall für alles Unbekannte: Inhalt gekürzt, aber ohne Verlust des Themas."""
    zeilen = [_e(m.betreff)] if mit_betreff else []
    pruefen = False
    for a in m.abschnitte[:5]:
        if a.titel and a.titel not in m.betreff:
            zeilen.append(_fett(a.titel))
        zeilen += [_satz(t) for t in a.texte[:3]]
        for tabelle in a.tabellen[:3]:
            if tabelle.kopf == ["Hinweis:"]:
                # Immer gleicher Hinweistext, ein kurzer Satz am Ende genügt.
                pruefen |= any("beabsichtigt" in z[0] for z in tabelle.zeilen)
                continue
            zeilen += _liste(["• " + _e(_kuerze(" · ".join(filter(None, z)), 200)) for z in tabelle.zeilen])
    zeilen += _liste([f"{_e(k)}: {_fett(_kuerze(v, 200))}" for k, v in m.felder.items()])
    if pruefen:
        zeilen += ["", "Bitte prüfen, ob das beabsichtigt war."]
    return zeilen or [_e(m.betreff)]


_DARSTELLUNG = {
    Typ.ANRUF: ("📞", "Anruf", _anruf),
    Typ.ANRUFBEANTWORTER: ("📼", "Anrufbeantworter", _anruf),
    Typ.HEIMNETZ: ("🖥", "Neue Geräte im Heimnetz", _heimnetz),
    Typ.PORTFREIGABEN: ("⚠️", "Neue Portfreigaben", _portfreigaben),
    Typ.UPDATE_GESTARTET: ("🔄", "Update gestartet", _update_gestartet),
    Typ.PUSH_SERVICE: ("🔔", "Push Service geändert", _push_service),
    Typ.AENDERUNG: ("📝", "Änderungsnotiz", _allgemein),
    Typ.INTERNET_ADRESSE: ("🌍", "Neue Internet-Adresse", _internet_adresse),
    Typ.FRITZOS_AKTUALISIERT: ("✅", "FRITZ!OS aktualisiert", _fritzos),
    Typ.GASTZUGANG: ("📶", "WLAN-Gastzugang", _gastzugang),
    Typ.BERICHT: ("📈", "Bericht", _bericht),
    Typ.VERPASSTER_ANRUF: ("📵", "Verpasster Anruf", _verpasster_anruf),
    Typ.ANMELDUNG: ("🔐", "Anmeldung am Speedport", _anmeldung),
    Typ.VPN: ("🔗", "VPN-Sitzung", _vpn),
    Typ.FIRMWARE_VERFUEGBAR: ("🆕", "Neue Firmware verfügbar", _firmware),
    Typ.FIRMWARE_INSTALLIERT: ("✅", "Firmware installiert", _firmware),
    Typ.SONSTIGES: ("✉️", "Mitteilung", _allgemein),
}


TITEL = {typ: f"{symbol} {titel}" for typ, (symbol, titel, _) in _DARSTELLUNG.items()}


def _hashtag(box: str) -> str:
    return "#" + (re.sub(r"\W+", "_", box).strip("_") or "fritzbox")


def _rahmen(m: RouterMail, anzeigename: str | None) -> tuple[list[str], list[str]]:
    symbol, titel, _ = _DARSTELLUNG[m.typ]
    box = _fett(anzeigename or m.box) + (f" · {_e(m.modell)}" if m.modell else "")
    zeile = f"{symbol} {_fett(titel)}"
    if m.typ is Typ.BERICHT:
        zeitpunkte = _zeitraum(m)
        zeile += " " + " – ".join(zeitpunkte) if zeitpunkte else ""
    return [f"🏠 {box}", zeile, ""], ["", _hashtag(anzeigename or m.box)]


def _passt(zeilen: list[str]) -> bool:
    # Telegram zählt den sichtbaren Text in UTF-16-Einheiten.
    sichtbar = unescape(re.sub(r"<[^>]+>", "", "\n".join(zeilen)))
    return len(sichtbar.encode("utf-16-le")) // 2 <= MAX_ZEICHEN


def formatiere(m: RouterMail, anzeigename: str | None = None) -> str:
    """Eine einzelne Nachricht, bei Überlänge gekürzt."""
    kopf, fuss = _rahmen(m, anzeigename)
    inhalt = _DARSTELLUNG[m.typ][2](m)
    if not _passt(kopf + inhalt + fuss):
        # Ganze Zeilen entfernen, damit keine HTML-Tags zerschnitten werden.
        while inhalt and not _passt(kopf + inhalt + ["…"] + fuss):
            inhalt.pop()
        inhalt.append("…")
    return "\n".join(kopf + inhalt + fuss)


def formatiere_alle(
    m: RouterMail, anzeigename: str | None = None, bericht: Berichtsinhalt = Berichtsinhalt.KURZ
) -> list[str]:
    """Wie formatiere, verteilt aber die Listen eines Berichts auf mehrere Nachrichten."""
    if m.typ is not Typ.BERICHT or bericht is Berichtsinhalt.KURZ:
        return [formatiere(m, anzeigename)]
    kopf, fuss = _rahmen(m, anzeigename)
    teile: list[list[str]] = [[]]
    for zeile in _bericht(m, bericht):
        if teile[-1] and not _passt(kopf + teile[-1] + [zeile] + fuss):
            teile.append([])
        teile[-1].append(zeile)
    return ["\n".join(kopf + teil + fuss) for teil in teile]
