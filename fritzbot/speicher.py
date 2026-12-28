"""Einstellungen und Bearbeitungsstand in einer SQLite-Datei."""

import os
import sqlite3
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path

from .mail import Berichtsinhalt, RouterMail
from .schluessel import Schluessel, SchluesselFehler


class Meldung(StrEnum):
    AN = "an"
    STUMM = "stumm"
    AUS = "aus"


class Status(StrEnum):
    OFFEN = "offen"  # noch nicht an Telegram übergeben
    ZUGESTELLT = "zugestellt"  # gemeldet, Aufräumen im Postfach steht aus
    ERLEDIGT = "erledigt"
    VERLOREN = "verloren"  # vor der Zustellung aus dem Posteingang verschwunden


@dataclass(frozen=True)
class Benutzer:
    id: int
    name: str
    passwort: str = field(repr=False)  # Hash
    admin: bool


@dataclass(frozen=True)
class Empfaenger:
    id: int
    name: str
    aktiv: bool
    imap_host: str
    imap_port: int
    imap_starttls: bool
    imap_benutzer: str
    imap_passwort: str = field(repr=False)
    papierkorb_ordner: str  # leer = automatisch suchen
    erlaubte_absender: str  # durch Komma getrennt, leer = alle
    telegram_token: str = field(repr=False)
    telegram_chat_id: str

    def absender_erlaubt(self, adresse: str) -> bool:
        erlaubt = {a.strip().lower() for a in self.erlaubte_absender.split(",") if a.strip()}
        return not erlaubt or adresse.lower() in erlaubt


@dataclass(frozen=True)
class Regel:
    meldung: Meldung = Meldung.AN
    papierkorb: bool = True
    bericht: Berichtsinhalt = Berichtsinhalt.KURZ
    protokoll: bool = False  # Ereignisse eines Berichts als Textdatei anhängen


@dataclass(frozen=True)
class Auftrag:
    id: int
    uid: int
    status: Status
    versuche: int
    papierkorb: bool


_SCHEMA = """
CREATE TABLE IF NOT EXISTS einstellung (
    name TEXT PRIMARY KEY,
    wert TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS benutzer (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE COLLATE NOCASE,
    passwort TEXT NOT NULL,
    admin INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS empfaenger (
    id INTEGER PRIMARY KEY,
    benutzer_id INTEGER REFERENCES benutzer(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    aktiv INTEGER NOT NULL DEFAULT 1,
    imap_host TEXT NOT NULL,
    imap_port INTEGER NOT NULL DEFAULT 993,
    imap_starttls INTEGER NOT NULL DEFAULT 0,
    imap_benutzer TEXT NOT NULL,
    imap_passwort TEXT NOT NULL,
    papierkorb_ordner TEXT NOT NULL DEFAULT '',
    erlaubte_absender TEXT NOT NULL DEFAULT '',
    telegram_token TEXT NOT NULL,
    telegram_chat_id TEXT NOT NULL,
    uidvalidity INTEGER,
    letzte_uid INTEGER
);
CREATE TABLE IF NOT EXISTS box (
    id INTEGER PRIMARY KEY,
    empfaenger_id INTEGER NOT NULL REFERENCES empfaenger(id) ON DELETE CASCADE,
    absender TEXT NOT NULL,
    name TEXT NOT NULL,
    anzeigename TEXT NOT NULL DEFAULT '',
    modell TEXT,
    hersteller TEXT NOT NULL DEFAULT 'fritzbox',
    zuletzt REAL,
    UNIQUE (empfaenger_id, absender)
);
-- box_id 0 gilt für alle Boxen des Empfängers. NULL übernimmt den nächsthöheren Wert.
CREATE TABLE IF NOT EXISTS regel (
    empfaenger_id INTEGER NOT NULL REFERENCES empfaenger(id) ON DELETE CASCADE,
    box_id INTEGER NOT NULL DEFAULT 0,
    typ TEXT NOT NULL,
    meldung TEXT,
    papierkorb INTEGER,
    bericht TEXT,
    protokoll INTEGER,
    PRIMARY KEY (empfaenger_id, box_id, typ)
);
CREATE TABLE IF NOT EXISTS mail (
    id INTEGER PRIMARY KEY,
    empfaenger_id INTEGER NOT NULL REFERENCES empfaenger(id) ON DELETE CASCADE,
    uidvalidity INTEGER NOT NULL,
    uid INTEGER NOT NULL,
    status TEXT NOT NULL,
    papierkorb INTEGER NOT NULL DEFAULT 0,
    versuche INTEGER NOT NULL DEFAULT 0,
    naechster_versuch REAL NOT NULL DEFAULT 0,
    fehler TEXT,
    box_id INTEGER,
    typ TEXT,
    betreff TEXT,
    zeit REAL NOT NULL,
    UNIQUE (empfaenger_id, uidvalidity, uid)
);
"""

_FELDER = (
    "name",
    "aktiv",
    "imap_host",
    "imap_port",
    "imap_starttls",
    "imap_benutzer",
    "imap_passwort",
    "papierkorb_ordner",
    "erlaubte_absender",
    "telegram_token",
    "telegram_chat_id",
)
# Liegen in der Datenbank nur verschlüsselt.
_GEHEIM = ("imap_passwort", "telegram_token")
_NEUE_SPALTEN = (
    ("empfaenger", "benutzer_id", "INTEGER REFERENCES benutzer(id) ON DELETE CASCADE"),
    ("regel", "bericht", "TEXT"),
    ("regel", "protokoll", "INTEGER"),
    ("box", "hersteller", "TEXT NOT NULL DEFAULT 'fritzbox'"),
)
_BOXFELDER = ("absender", "name", "anzeigename", "modell", "hersteller")
_REGELFELDER = ("meldung", "papierkorb", "bericht", "protokoll")


class Speicher:
    """Jeder Zugriff öffnet eine eigene Verbindung und ist damit threadsicher."""

    def __init__(self, pfad: Path | str, schluessel: Schluessel):
        self.pfad = Path(pfad)
        self.schluessel = schluessel
        self.pfad.parent.mkdir(parents=True, exist_ok=True)
        # Der Verlauf enthält Namen und Rufnummern.
        os.close(os.open(self.pfad, os.O_CREAT | os.O_RDWR, 0o600))
        os.chmod(self.pfad, 0o600)
        with self._db() as db:
            db.execute("PRAGMA journal_mode = WAL")
            db.executescript(_SCHEMA)
            # Datenbanken früherer Versionen ergänzen.
            for tabelle, spalte, art in _NEUE_SPALTEN:
                if spalte not in {z["name"] for z in db.execute(f"PRAGMA table_info({tabelle})")}:
                    db.execute(f"ALTER TABLE {tabelle} ADD COLUMN {spalte} {art}")
            self._einzelkonto_uebernehmen(db)
        self._klartext_verschluesseln()

    def _klartext_verschluesseln(self) -> None:
        """Einmalig für Datenbanken aus der Zeit, als die Zugangsdaten im Klartext gespeichert wurden."""
        with self._db() as db:
            if db.execute("PRAGMA user_version").fetchone()[0] >= 1:
                return
            db.execute("BEGIN IMMEDIATE")
            for z in db.execute("SELECT id, imap_passwort, telegram_token FROM empfaenger").fetchall():
                db.execute(
                    "UPDATE empfaenger SET imap_passwort = ?, telegram_token = ? WHERE id = ?",
                    (*(self.schluessel.verschluesseln(z[f]) for f in _GEHEIM), z["id"]),
                )
            db.execute("DELETE FROM einstellung WHERE name = 'sitzungsschluessel'")
            db.execute("PRAGMA user_version = 1")
        # Gelöschte Werte stehen sonst weiter in freien Bereichen der Datei und im WAL.
        with self._db() as db:
            db.execute("VACUUM")
            db.execute("PRAGMA wal_checkpoint(TRUNCATE)")

    def schluessel_passt(self) -> bool:
        try:
            self.empfaenger()
        except SchluesselFehler:
            return False
        return True

    def zugangsdaten_verwerfen(self, benutzer_id: int | None = None) -> None:
        """Pausiert die Empfänger und löscht ihre Geheimnisse, ohne benutzer_id bei allen Benutzern."""
        leer = self.schluessel.verschluesseln("")
        with self._db() as db:
            db.execute(
                """UPDATE empfaenger SET aktiv = 0, imap_passwort = :leer, telegram_token = :leer
                   WHERE :benutzer IS NULL OR benutzer_id = :benutzer""",
                {"leer": leer, "benutzer": benutzer_id},
            )

    @staticmethod
    def _einzelkonto_uebernehmen(db) -> None:
        """Früher gab es nur ein Passwort. Daraus wird der Administrator, dem alles Bisherige gehört."""
        z = db.execute("SELECT wert FROM einstellung WHERE name = 'passwort'").fetchone()
        if z:
            konto = db.execute("INSERT INTO benutzer (name, passwort, admin) VALUES ('admin', ?, 1)", (z["wert"],))
            db.execute("UPDATE empfaenger SET benutzer_id = ? WHERE benutzer_id IS NULL", (konto.lastrowid,))
            db.execute("DELETE FROM einstellung WHERE name = 'passwort'")

    @contextmanager
    def _db(self):
        db = sqlite3.connect(self.pfad, timeout=30)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        try:
            with db:
                yield db
        finally:
            db.close()

    # --- Benutzer ----------------------------------------------------------

    def alle_benutzer(self) -> list[Benutzer]:
        with self._db() as db:
            zeilen = db.execute("SELECT * FROM benutzer ORDER BY name").fetchall()
        return [Benutzer(z["id"], z["name"], z["passwort"], bool(z["admin"])) for z in zeilen]

    def benutzer(self, benutzer_id: int) -> Benutzer | None:
        return next((b for b in self.alle_benutzer() if b.id == benutzer_id), None)

    def benutzer_mit_namen(self, name: str) -> Benutzer | None:
        with self._db() as db:
            z = db.execute("SELECT id FROM benutzer WHERE name = ?", (name,)).fetchone()
        return self.benutzer(z["id"]) if z else None

    def ersten_benutzer_anlegen(self, name: str, passwort_hash: str) -> int | None:
        """Legt den Administrator an. Liefert None, wenn es schon Benutzer gibt."""
        with self._db() as db:
            neu = db.execute(
                """INSERT INTO benutzer (name, passwort, admin)
                   SELECT ?, ?, 1 WHERE NOT EXISTS (SELECT 1 FROM benutzer)""",
                (name, passwort_hash),
            )
            if neu.rowcount != 1:
                return None
            db.execute("UPDATE empfaenger SET benutzer_id = ? WHERE benutzer_id IS NULL", (neu.lastrowid,))
            return neu.lastrowid

    def benutzer_anlegen(self, name: str, passwort_hash: str, admin: bool = False) -> int | None:
        """Liefert None, wenn der Name vergeben ist."""
        with self._db() as db:
            neu = db.execute(
                "INSERT OR IGNORE INTO benutzer (name, passwort, admin) VALUES (?, ?, ?)", (name, passwort_hash, admin)
            )
            return neu.lastrowid if neu.rowcount == 1 else None

    def passwort_setzen(self, benutzer_id: int, passwort_hash: str) -> None:
        with self._db() as db:
            db.execute("UPDATE benutzer SET passwort = ? WHERE id = ?", (passwort_hash, benutzer_id))

    def verlauf_loeschen(self, benutzer_id: int) -> None:
        with self._db() as db:
            db.execute(
                """DELETE FROM mail WHERE status IN (?, ?)
                   AND empfaenger_id IN (SELECT id FROM empfaenger WHERE benutzer_id = ?)""",
                (Status.ERLEDIGT, Status.VERLOREN, benutzer_id),
            )

    def benutzer_loeschen(self, benutzer_id: int) -> None:
        """Löscht auch alle Empfänger des Benutzers."""
        with self._db() as db:
            db.execute("DELETE FROM benutzer WHERE id = ?", (benutzer_id,))

    # --- Empfänger ---------------------------------------------------------

    def empfaenger(self, nur_aktive: bool = False, benutzer_id: int | None = None) -> list[Empfaenger]:
        """Ohne benutzer_id die Empfänger aller Benutzer."""
        with self._db() as db:
            zeilen = db.execute(
                """SELECT * FROM empfaenger WHERE (aktiv OR NOT :nur_aktive)
                   AND (:benutzer IS NULL OR benutzer_id = :benutzer) ORDER BY name""",
                {"nur_aktive": nur_aktive, "benutzer": benutzer_id},
            ).fetchall()
        umwandeln = {"aktiv": bool, "imap_starttls": bool} | dict.fromkeys(_GEHEIM, self.schluessel.entschluesseln)
        return [
            Empfaenger(id=z["id"], **{f: umwandeln[f](z[f]) if f in umwandeln else z[f] for f in _FELDER})
            for z in zeilen
        ]

    def empfaenger_anlegen(self, benutzer_id: int, **werte) -> int:
        with self._db() as db:
            return self._anlegen(db, benutzer_id, werte)

    def _anlegen(self, db, benutzer_id: int, werte: dict) -> int:
        werte = self._fuer_datenbank(werte)
        spalten = ", ".join(werte)
        platz = ", ".join("?" * len(werte))
        return db.execute(
            f"INSERT INTO empfaenger (benutzer_id, {spalten}) VALUES (?, {platz})",  # noqa: S608 - Spalten sind geprüft
            (benutzer_id, *werte.values()),
        ).lastrowid

    def empfaenger_aendern(self, empfaenger_id: int, **werte) -> None:
        with self._db() as db:
            self._aendern(db, empfaenger_id, werte)

    def _aendern(self, db, empfaenger_id: int, werte: dict) -> None:
        werte = self._fuer_datenbank(werte)
        alt = db.execute("SELECT * FROM empfaenger WHERE id = ?", (empfaenger_id,)).fetchone()
        db.execute(
            f"UPDATE empfaenger SET {', '.join(f'{k} = ?' for k in werte)} WHERE id = ?",  # noqa: S608 - Spalten sind geprüft
            (*werte.values(), empfaenger_id),
        )
        # Vielleicht behebt die Änderung einen Fehler: Wartendes sofort neu versuchen.
        db.execute("UPDATE mail SET naechster_versuch = 0 WHERE empfaenger_id = ?", (empfaenger_id,))
        # Anderes Postfach: Der alte Lesestand hat dort keine Bedeutung.
        if alt and any(k in werte and werte[k] != alt[k] for k in ("imap_host", "imap_benutzer")):
            db.execute(
                "UPDATE empfaenger SET uidvalidity = NULL, letzte_uid = NULL WHERE id = ?",
                (empfaenger_id,),
            )
            self._offene_verwerfen(db, empfaenger_id, "Postfach wurde gewechselt")

    def empfaenger_loeschen(self, empfaenger_id: int) -> None:
        with self._db() as db:
            db.execute("DELETE FROM empfaenger WHERE id = ?", (empfaenger_id,))

    def _fuer_datenbank(self, werte: dict) -> dict:
        if unbekannt := set(werte) - set(_FELDER):
            raise ValueError(f"Unbekannte Felder: {', '.join(sorted(unbekannt))}")
        return {f: self.schluessel.verschluesseln(w) if f in _GEHEIM else w for f, w in werte.items()}

    # --- Boxen und Regeln --------------------------------------------------

    def box_gesehen(self, empfaenger_id: int, mail: RouterMail) -> tuple[int, str]:
        """Legt die Box bei Bedarf an und liefert (id, anzeigename)."""
        with self._db() as db:
            z = db.execute(
                """INSERT INTO box (empfaenger_id, absender, name, modell, hersteller, zuletzt)
                   VALUES (?, ?, ?, ?, ?, ?)
                   ON CONFLICT (empfaenger_id, absender) DO UPDATE SET
                       name = excluded.name, modell = COALESCE(excluded.modell, modell),
                       hersteller = excluded.hersteller, zuletzt = excluded.zuletzt
                   RETURNING id, anzeigename""",
                (empfaenger_id, mail.absender, mail.box, mail.modell, mail.hersteller, time.time()),
            ).fetchone()
        return z["id"], z["anzeigename"]

    def boxen(self, empfaenger_id: int) -> list[dict]:
        with self._db() as db:
            return [
                dict(z) for z in db.execute("SELECT * FROM box WHERE empfaenger_id = ? ORDER BY name", (empfaenger_id,))
            ]

    def box_umbenennen(self, box_id: int, anzeigename: str) -> None:
        with self._db() as db:
            db.execute("UPDATE box SET anzeigename = ? WHERE id = ?", (anzeigename.strip(), box_id))

    def regel_setzen(self, empfaenger_id: int, typ: str, box_id: int = 0, **werte) -> None:
        """Ersetzt die Regel. Fehlende Werte und None übernehmen die nächsthöhere Ebene."""
        if unbekannt := set(werte) - set(_REGELFELDER):
            raise ValueError(f"Unbekannte Felder: {', '.join(sorted(unbekannt))}")
        with self._db() as db:
            db.execute(
                "DELETE FROM regel WHERE empfaenger_id = ? AND box_id = ? AND typ = ?", (empfaenger_id, box_id, typ)
            )
            if any(wert is not None for wert in werte.values()):
                self._regel_einfuegen(db, empfaenger_id, box_id, {"typ": typ} | werte)

    @staticmethod
    def _regel_einfuegen(db, empfaenger_id: int, box_id: int, werte: dict) -> None:
        db.execute(
            """INSERT OR REPLACE INTO regel (empfaenger_id, box_id, typ, meldung, papierkorb, bericht, protokoll)
               VALUES (:empfaenger_id, :box_id, :typ, :meldung, :papierkorb, :bericht, :protokoll)""",
            {"empfaenger_id": empfaenger_id, "box_id": box_id} | dict.fromkeys(_REGELFELDER) | werte,
        )

    def regeln(self, empfaenger_id: int, box_id: int = 0) -> dict[str, dict]:
        """Nur die auf dieser Ebene festgelegten Werte je Nachrichtentyp, sonst None."""
        with self._db() as db:
            zeilen = db.execute(
                "SELECT typ, meldung, papierkorb, bericht, protokoll FROM regel WHERE empfaenger_id = ? AND box_id = ?",
                (empfaenger_id, box_id),
            ).fetchall()
        return {z["typ"]: dict(z) for z in zeilen}

    def regel(self, empfaenger_id: int, box_id: int, typ: str) -> Regel:
        """Wirksame Regel: Box vor Empfänger vor Voreinstellung, je Wert einzeln."""
        ebenen = [self.regeln(empfaenger_id, ebene).get(typ, {}) for ebene in dict.fromkeys((box_id, 0))]

        def wert(name: str):
            return next((e[name] for e in ebenen if e.get(name) is not None), getattr(Regel, name))

        return Regel(
            Meldung(wert("meldung")), bool(wert("papierkorb")), Berichtsinhalt(wert("bericht")), bool(wert("protokoll"))
        )

    # --- Export und Import --------------------------------------------------

    def exportieren(self, benutzer_id: int) -> list[dict]:
        """Alle Einstellungen des Benutzers samt Zugangsdaten, ohne Verlauf und interne Nummern."""

        def regeln(empfaenger_id: int, box_id: int) -> list[dict]:
            ja_nein = ("papierkorb", "protokoll")
            return [
                {k: bool(w) if k in ja_nein and w is not None else w for k, w in r.items()}
                for r in self.regeln(empfaenger_id, box_id).values()
            ]

        return [
            {f: getattr(e, f) for f in _FELDER}
            | {
                "regeln": regeln(e.id, 0),
                "boxen": [{f: b[f] for f in _BOXFELDER} | {"regeln": regeln(e.id, b["id"])} for b in self.boxen(e.id)],
            }
            for e in self.empfaenger(benutzer_id=benutzer_id)
        ]

    def importieren(self, benutzer_id: int, liste: list[dict]) -> tuple[int, int]:
        """Übernimmt geprüfte Exportdaten ganz oder gar nicht. Liefert (neu, aktualisiert)."""
        frei = self.empfaenger(benutzer_id=benutzer_id)
        ziele: dict[int, int] = {}
        # Gleiches Postfach heißt gleicher Empfänger, sonst würde doppelt gemeldet. Bei mehreren zählt zuerst der Name.
        for merkmale in (("imap_host", "imap_benutzer", "name"), ("imap_host", "imap_benutzer")):
            for i, daten in enumerate(liste):
                treffer = next((e for e in frei if all(getattr(e, m) == daten[m] for m in merkmale)), None)
                if i not in ziele and treffer:
                    ziele[i] = treffer.id
                    frei.remove(treffer)
        with self._db() as db:
            for i, daten in enumerate(liste):
                werte = {f: daten[f] for f in _FELDER}
                if i in ziele:
                    # Pausierte Empfänger dürfen ohne Geheimnisse in der Datei stehen, vorhandene dann behalten.
                    self._aendern(db, ziele[i], {f: w for f, w in werte.items() if w or f not in _GEHEIM})
                eid = ziele.get(i) or self._anlegen(db, benutzer_id, werte)
                self._regeln_ersetzen(db, eid, 0, daten["regeln"])
                for box in daten["boxen"]:
                    box_id = db.execute(
                        """INSERT INTO box (empfaenger_id, absender, name, anzeigename, modell, hersteller)
                           VALUES (:eid, :absender, :name, :anzeigename, :modell, :hersteller)
                           ON CONFLICT (empfaenger_id, absender) DO UPDATE SET anzeigename = excluded.anzeigename
                           RETURNING id""",
                        {"eid": eid} | {f: box[f] for f in _BOXFELDER},
                    ).fetchone()["id"]
                    self._regeln_ersetzen(db, eid, box_id, box["regeln"])
        return len(liste) - len(ziele), len(ziele)

    def _regeln_ersetzen(self, db, empfaenger_id: int, box_id: int, regeln: list[dict]) -> None:
        db.execute("DELETE FROM regel WHERE empfaenger_id = ? AND box_id = ?", (empfaenger_id, box_id))
        for regel in regeln:
            self._regel_einfuegen(db, empfaenger_id, box_id, regel)

    # --- Bearbeitungsstand -------------------------------------------------

    def lesestand(self, empfaenger_id: int) -> tuple[int | None, int | None]:
        with self._db() as db:
            z = db.execute("SELECT uidvalidity, letzte_uid FROM empfaenger WHERE id = ?", (empfaenger_id,)).fetchone()
        return (z["uidvalidity"], z["letzte_uid"]) if z else (None, None)

    def lesestand_neu(self, empfaenger_id: int, uidvalidity: int, letzte_uid: int) -> None:
        """Beginnt neu, z. B. beim ersten Start oder wenn der Server die UIDs neu vergibt."""
        with self._db() as db:
            self._offene_verwerfen(db, empfaenger_id, "Server hat die Mail-Nummern neu vergeben")
            db.execute(
                "UPDATE empfaenger SET uidvalidity = ?, letzte_uid = ? WHERE id = ?",
                (uidvalidity, letzte_uid, empfaenger_id),
            )

    def mails_vormerken(self, empfaenger_id: int, uidvalidity: int, uids: list[int], letzte_uid: int) -> None:
        """Merkt neue Fritzbox-Mails vor und rückt den Lesestand in einem Schritt weiter."""
        with self._db() as db:
            db.executemany(
                "INSERT OR IGNORE INTO mail (empfaenger_id, uidvalidity, uid, status, zeit) VALUES (?, ?, ?, ?, ?)",
                [(empfaenger_id, uidvalidity, uid, Status.OFFEN, time.time()) for uid in uids],
            )
            db.execute(
                "UPDATE empfaenger SET letzte_uid = MAX(COALESCE(letzte_uid, 0), ?) WHERE id = ?",
                (letzte_uid, empfaenger_id),
            )

    def mails_erneut_vormerken(self, empfaenger_id: int, uidvalidity: int, uids: list[int]) -> None:
        """Merkt Mails auch dann vor, wenn sie schon einmal bearbeitet wurden."""
        with self._db() as db:
            db.executemany(
                """INSERT INTO mail (empfaenger_id, uidvalidity, uid, status, zeit) VALUES (?, ?, ?, ?, ?)
                   ON CONFLICT DO UPDATE SET status = excluded.status, zeit = excluded.zeit,
                       papierkorb = 0, versuche = 0, naechster_versuch = 0, fehler = NULL
                   -- Schon gemeldet und nur noch nicht verschoben: nicht doppelt melden.
                   WHERE mail.status <> ?""",
                [(empfaenger_id, uidvalidity, uid, Status.OFFEN, time.time(), Status.ZUGESTELLT) for uid in uids],
            )

    def anzahl_wartend(self, empfaenger_id: int) -> int:
        with self._db() as db:
            return db.execute(
                "SELECT COUNT(*) FROM mail WHERE empfaenger_id = ? AND status IN (?, ?)",
                (empfaenger_id, Status.OFFEN, Status.ZUGESTELLT),
            ).fetchone()[0]

    def offene_aufschieben(self, empfaenger_id: int, sekunden: float) -> None:
        """Verschiebt alle noch nicht gemeldeten Mails, z. B. wenn Telegram eine Pause verlangt."""
        bis = time.time() + sekunden
        with self._db() as db:
            db.execute(
                "UPDATE mail SET naechster_versuch = MAX(naechster_versuch, ?) WHERE empfaenger_id = ? AND status = ?",
                (bis, empfaenger_id, Status.OFFEN),
            )

    def faellige(self, empfaenger_id: int) -> list[Auftrag]:
        with self._db() as db:
            zeilen = db.execute(
                """SELECT id, uid, status, versuche, papierkorb FROM mail
                   WHERE empfaenger_id = ? AND status IN (?, ?) AND naechster_versuch <= ? ORDER BY uid""",
                (empfaenger_id, Status.OFFEN, Status.ZUGESTELLT, time.time()),
            ).fetchall()
        return [Auftrag(z["id"], z["uid"], Status(z["status"]), z["versuche"], bool(z["papierkorb"])) for z in zeilen]

    def naechster_versuch(self, empfaenger_id: int) -> float | None:
        with self._db() as db:
            return db.execute(
                "SELECT MIN(naechster_versuch) FROM mail WHERE empfaenger_id = ? AND status IN (?, ?)",
                (empfaenger_id, Status.OFFEN, Status.ZUGESTELLT),
            ).fetchone()[0]

    def mail_beschreiben(self, mail_id: int, box_id: int, typ: str, betreff: str) -> None:
        with self._db() as db:
            db.execute("UPDATE mail SET box_id = ?, typ = ?, betreff = ? WHERE id = ?", (box_id, typ, betreff, mail_id))

    def mail_vergessen(self, mail_id: int) -> None:
        """Für Mails, die sich nach dem Laden als fremd herausstellen."""
        with self._db() as db:
            db.execute("DELETE FROM mail WHERE id = ?", (mail_id,))

    def mail_status(self, mail_id: int, status: Status, papierkorb: bool = False, fehler: str | None = None) -> None:
        with self._db() as db:
            db.execute(
                """UPDATE mail SET status = ?, papierkorb = ?, fehler = ?, versuche = 0, naechster_versuch = 0
                   WHERE id = ?""",
                (status, papierkorb, fehler, mail_id),
            )

    def mail_fehlgeschlagen(self, mail_id: int, fehler: str, warten: float) -> None:
        with self._db() as db:
            db.execute(
                "UPDATE mail SET versuche = versuche + 1, naechster_versuch = ?, fehler = ? WHERE id = ?",
                (time.time() + warten, fehler, mail_id),
            )

    def letzte_mails(self, empfaenger_id: int, anzahl: int = 50) -> list[dict]:
        with self._db() as db:
            return [
                dict(z)
                for z in db.execute(
                    """SELECT mail.*, COALESCE(NULLIF(box.anzeigename, ''), box.name) AS box
                   FROM mail LEFT JOIN box ON box.id = mail.box_id
                   WHERE mail.empfaenger_id = ? ORDER BY mail.zeit DESC, mail.uid DESC LIMIT ?""",
                    (empfaenger_id, anzahl),
                )
            ]

    def aufraeumen(self, tage: int = 90) -> None:
        with self._db() as db:
            db.execute(
                "DELETE FROM mail WHERE status IN (?, ?) AND zeit < ?",
                (Status.ERLEDIGT, Status.VERLOREN, time.time() - tage * 86400),
            )

    @staticmethod
    def _offene_verwerfen(db, empfaenger_id: int, grund: str) -> None:
        db.execute(
            "UPDATE mail SET status = ?, fehler = ? WHERE empfaenger_id = ? AND status IN (?, ?)",
            (Status.VERLOREN, grund, empfaenger_id, Status.OFFEN, Status.ZUGESTELLT),
        )
