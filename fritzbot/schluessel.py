"""Verschlüsselung der Zugangsdaten in der Datenbank und in Exportdateien."""

import base64
import binascii
import hashlib
import hmac
import os
import secrets
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

SALZ_LAENGE = 16


class SchluesselFehler(Exception):
    """Der Schlüssel oder das Passwort passt nicht zu den Daten."""


class Schluessel:
    def __init__(self, roh: bytes):
        self._fernet = Fernet(roh)
        # Eigener Wert für die Anmelde-Cookies, damit er nicht in der Datenbank stehen muss.
        self.sitzung = hmac.digest(roh, b"sitzung", hashlib.sha256)

    @classmethod
    def laden(cls, pfad: Path | str) -> "Schluessel":
        """Liest die Schlüsseldatei und legt sie beim ersten Start an."""
        pfad = Path(pfad)
        pfad.parent.mkdir(parents=True, exist_ok=True)
        try:
            datei = os.open(pfad, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError:
            pass
        else:
            with os.fdopen(datei, "wb") as f:
                f.write(Fernet.generate_key())
                f.flush()
                os.fsync(f.fileno())
        try:
            return cls(pfad.read_bytes().strip())
        except ValueError:
            raise SchluesselFehler(f"{pfad} enthält keinen gültigen Schlüssel") from None

    def verschluesseln(self, text: str) -> str:
        return self._fernet.encrypt(text.encode()).decode()

    def entschluesseln(self, text: str) -> str:
        try:
            return self._fernet.decrypt(text).decode()
        except InvalidToken:
            raise SchluesselFehler("Der Schlüssel passt nicht zu den gespeicherten Zugangsdaten") from None


def _aus_passwort(passwort: str, salz: bytes) -> Fernet:
    # Absichtlich langsam und speicherhungrig, das bremst das Durchprobieren einer entwendeten Datei.
    ableitung = Scrypt(salt=salz, length=32, n=2**16, r=8, p=2)
    return Fernet(base64.urlsafe_b64encode(ableitung.derive(passwort.encode())))


def mit_passwort_verschluesseln(inhalt: bytes, passwort: str) -> dict[str, str]:
    salz = secrets.token_bytes(SALZ_LAENGE)
    return {"salz": base64.b64encode(salz).decode(), "daten": _aus_passwort(passwort, salz).encrypt(inhalt).decode()}


def mit_passwort_entschluesseln(paket: dict, passwort: str) -> bytes:
    try:
        salz = base64.b64decode(paket["salz"], validate=True)
        return _aus_passwort(passwort, salz).decrypt(paket["daten"])
    except (KeyError, TypeError, ValueError, binascii.Error, InvalidToken):
        raise SchluesselFehler("Das Passwort passt nicht zur Datei, oder sie ist beschädigt.") from None
