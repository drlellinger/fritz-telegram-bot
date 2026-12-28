"""Übersicht sowie Regeln, Mails und Zugangsdaten der Empfänger."""

from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from ..mail import Berichtsinhalt, Hersteller, Typ, typen
from ..speicher import Meldung
from .formular import fehlende_felder, lies_empfaenger
from .kontext import kontext

MAX_ANZEIGENAME = 60
BERICHTE = {
    Berichtsinhalt.KURZ: "nur Gesamtzahlen",
    Berichtsinhalt.ANRUFE: "mit Anrufliste",
    Berichtsinhalt.GERAETE: "mit Geräteliste",
    Berichtsinhalt.ALLES: "mit Anruf- und Geräteliste",
}

seiten = Blueprint("empfaenger", __name__)


@seiten.get("/")
def uebersicht():
    k = kontext()
    karten = [
        {
            "e": e,
            "zustand": k.zustand(e),
            "boxen": k.speicher.boxen(e.id),
            "mails": k.speicher.letzte_mails(e.id, 1),
            "wartend": k.speicher.anzahl_wartend(e.id),
        }
        for e in k.eigene_empfaenger()
    ]
    return render_template("uebersicht.html", karten=karten)


@seiten.route("/empfaenger/neu", methods=["GET", "POST"], defaults={"empfaenger_id": None})
@seiten.route("/empfaenger/<int:empfaenger_id>/bearbeiten", methods=["GET", "POST"])
def bearbeiten(empfaenger_id):
    k = kontext()
    alt = k.empfaenger(empfaenger_id) if empfaenger_id else None
    e = alt
    if request.method == "POST":
        e, fehler = lies_empfaenger(alt)
        fehler = fehler or fehlende_felder(e)
        if not fehler:
            werte = {name: wert for name, wert in vars(e).items() if name != "id"}
            if alt:
                k.speicher.empfaenger_aendern(alt.id, **werte)
            else:
                empfaenger_id = k.speicher.empfaenger_anlegen(g.benutzer.id, **werte)
            k.dienst.abgleichen()
            flash("Gespeichert.", "erfolg")
            return redirect(url_for("empfaenger.regeln", empfaenger_id=empfaenger_id))
        for text in fehler:
            flash(text, "fehler")
    return render_template("bearbeiten.html", e=e, alt=alt, zustand=k.zustand(alt) if alt else None)


@seiten.post("/empfaenger/<int:empfaenger_id>/loeschen")
def loeschen(empfaenger_id):
    k = kontext()
    e = k.empfaenger(empfaenger_id)
    k.speicher.empfaenger_loeschen(e.id)
    k.dienst.abgleichen()
    flash(f"„{e.name}“ wurde gelöscht. Die Mails im Postfach bleiben unverändert.", "erfolg")
    return redirect(url_for("empfaenger.uebersicht"))


@seiten.get("/empfaenger/<int:empfaenger_id>/mails")
def mails(empfaenger_id):
    k = kontext()
    e = k.empfaenger(empfaenger_id)
    return render_template(
        "mails.html",
        e=e,
        zustand=k.zustand(e),
        mails=k.speicher.letzte_mails(e.id, 50),
        wartend=k.speicher.anzahl_wartend(e.id),
    )


@seiten.post("/empfaenger/<int:empfaenger_id>/nachholen")
def nachholen(empfaenger_id):
    e = kontext().empfaenger(empfaenger_id)
    if kontext().dienst.nachholen(e.id):
        flash(
            "Der Posteingang wird jetzt verarbeitet. Bei vielen Mails dauert das etwas, "
            "weil Telegram nur etwa eine Nachricht pro Sekunde annimmt.",
            "erfolg",
        )
    else:
        flash("Das Postfach ist gerade nicht verbunden.", "fehler")
    return redirect(url_for("empfaenger.mails", empfaenger_id=e.id))


def _sichtbare_typen(boxen: list[dict], box: dict | None) -> list[Typ]:
    """Nur Nachrichten, die die vorhandenen Geräte auch verschicken."""
    hersteller = {Hersteller(b["hersteller"]) for b in ([box] if box else boxen)} or {Hersteller.FRITZBOX}
    sichtbar = {typ for h in hersteller for typ in typen(h)}
    return [typ for typ in Typ if typ in sichtbar]


@seiten.get("/empfaenger/<int:empfaenger_id>")
def regeln(empfaenger_id):
    k = kontext()
    e = k.empfaenger(empfaenger_id)
    boxen = k.speicher.boxen(e.id)
    box = None
    if box_id := request.args.get("box", 0, type=int):
        box = next((b for b in boxen if b["id"] == box_id), None) or abort(404)
    eigene = k.speicher.regeln(e.id, box_id)
    zeilen = [
        {"typ": typ, "eigen": eigene.get(typ, {}), "basis": k.speicher.regel(e.id, 0, typ)}
        for typ in _sichtbare_typen(boxen, box)
    ]
    return render_template(
        "empfaenger.html",
        e=e,
        zustand=k.zustand(e),
        boxen=boxen,
        box=box,
        zeilen=zeilen,
        meldungen=list(Meldung),
        berichte=BERICHTE,
    )


def _auswahl(feld: str, erlaubt: dict):
    """Wert eines Auswahlfelds, None für „wie alle“ und alles Unbekannte."""
    return erlaubt.get(request.form.get(feld, ""))


@seiten.post("/empfaenger/<int:empfaenger_id>/regeln")
def regeln_speichern(empfaenger_id):
    speicher = kontext().speicher
    e = kontext().empfaenger(empfaenger_id)
    box_id = request.form.get("box", 0, type=int)
    if box_id and box_id not in {b["id"] for b in speicher.boxen(e.id)}:
        abort(404)
    ja_nein = {"ja": True, "nein": False}
    # Ausgeblendete Typen fehlen im Formular und behalten ihre Regel.
    for typ in (t for t in Typ if f"meldung-{t}" in request.form):
        werte = {
            "meldung": _auswahl(f"meldung-{typ}", {m.value: m for m in Meldung}),
            "papierkorb": _auswahl(f"papierkorb-{typ}", ja_nein),
        }
        if typ is Typ.BERICHT:
            werte["bericht"] = _auswahl("bericht", {b.value: b for b in Berichtsinhalt})
            werte["protokoll"] = _auswahl("protokoll", ja_nein)
        speicher.regel_setzen(e.id, typ, box_id, **werte)
    if box_id:
        speicher.box_umbenennen(box_id, request.form.get("anzeigename", "")[:MAX_ANZEIGENAME])
    flash("Regeln gespeichert. Sie gelten ab der nächsten Mail.", "erfolg")
    return redirect(url_for("empfaenger.regeln", empfaenger_id=e.id, box=box_id or None))
