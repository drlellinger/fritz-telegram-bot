"""Zeigt, wie .eml-Dateien in Telegram aussehen: python -m fritzbot.vorschau [--listen] DATEI..."""

import sys
from pathlib import Path

from .darstellung import ereignisprotokoll, formatiere_alle
from .mail import Berichtsinhalt, erkenne, lese_nachricht, parse

bericht = Berichtsinhalt.ALLES if "--listen" in sys.argv else Berichtsinhalt.KURZ
for pfad in (a for a in sys.argv[1:] if a != "--listen"):
    nachricht = lese_nachricht(Path(pfad).read_bytes())
    print(f"===== {Path(pfad).name}")
    if not erkenne(nachricht):
        print("(keine Router-Mail, bleibt unberührt)\n")
        continue
    mail = parse(nachricht)
    print("\n--- nächste Nachricht ---\n".join(formatiere_alle(mail, bericht=bericht)))
    if bericht is Berichtsinhalt.ALLES and (protokoll := ereignisprotokoll(mail)):
        print(f"[Textdatei: {protokoll[0]}, {len(protokoll[1])} Bytes]")
        print("\n".join(protokoll[1].decode("utf-8-sig").splitlines()[:7]))
    for anhang in mail.anhaenge:
        print(f"[Anhang: {anhang.name}, {anhang.mime_typ}, {len(anhang.daten)} Bytes]")
    print()
