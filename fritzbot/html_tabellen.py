"""Zerlegt das HTML der Fritzbox-Mails in seine Tabellen.

Die Mails bestehen aus tief verschachtelten Layout-Tabellen. Jede Zelle wird
der innersten Tabelle zugeordnet, reine Layout-Tabellen fallen dadurch weg.
"""

from dataclasses import dataclass, field
from html.parser import HTMLParser


@dataclass
class Tabelle:
    zeilen: list[list[str]] = field(default_factory=list)
    kopf: list[str] | None = None

    @property
    def einzeltext(self) -> str | None:
        """Text, falls die Tabelle nur aus einer einzigen Zelle besteht."""
        if self.kopf is None and len(self.zeilen) == 1 and len(self.zeilen[0]) == 1:
            return self.zeilen[0][0]
        return None

    def als_dicts(self) -> list[dict[str, str]]:
        return [dict(zip(self.kopf or [], z, strict=False)) for z in self.zeilen]


class _Offen:
    def __init__(self, tabelle: Tabelle):
        self.tabelle = tabelle
        self.zeile: list[tuple[bool, list[str]]] | None = None
        self.zeile_hat_tabelle = False


class _Parser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tabellen: list[Tabelle] = []
        self._stapel: list[_Offen] = []
        self._ignorieren = 0

    def handle_starttag(self, tag, _attrs):
        if tag in ("style", "script"):
            self._ignorieren += 1
        elif tag == "table":
            if self._stapel:
                self._stapel[-1].zeile_hat_tabelle = True
            tabelle = Tabelle()
            self.tabellen.append(tabelle)
            self._stapel.append(_Offen(tabelle))
        elif not self._stapel:
            return
        elif tag == "tr":
            self._zeile_beenden()
            self._stapel[-1].zeile = []
        elif tag in ("td", "th"):
            if self._stapel[-1].zeile is None:
                self._stapel[-1].zeile = []
            self._stapel[-1].zeile.append((tag == "th", []))
        elif tag in ("br", "li", "p", "div"):
            self.handle_data(" ")

    def handle_endtag(self, tag):
        if tag in ("style", "script"):
            self._ignorieren = max(0, self._ignorieren - 1)
        elif not self._stapel:
            return
        elif tag == "tr":
            self._zeile_beenden()
        elif tag == "table":
            self._zeile_beenden()
            self._stapel.pop()

    def handle_data(self, data):
        if self._ignorieren or not self._stapel or not self._stapel[-1].zeile:
            return
        self._stapel[-1].zeile[-1][1].append(data)

    def _zeile_beenden(self):
        offen = self._stapel[-1]
        zeile, offen.zeile = offen.zeile, None
        hat_tabelle, offen.zeile_hat_tabelle = offen.zeile_hat_tabelle, False
        if not zeile:
            return
        zellen = [" ".join("".join(teile).split()) for _, teile in zeile]
        if not any(zellen) and (hat_tabelle or len(zellen) == 1):
            return
        nur_kopf = all(ist_kopf for ist_kopf, _ in zeile)
        if nur_kopf and offen.tabelle.kopf is None and not offen.tabelle.zeilen:
            offen.tabelle.kopf = zellen
        else:
            offen.tabelle.zeilen.append(zellen)


def lese_tabellen(html: str) -> list[Tabelle]:
    parser = _Parser()
    parser.feed(html)
    parser.close()
    return [t for t in parser.tabellen if t.zeilen or t.kopf]
