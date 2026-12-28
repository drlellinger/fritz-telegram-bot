#!/usr/bin/env bash
# Startet ein fertiges Image wie im Betrieb und prüft es:  tests/docker.sh IMAGE PLATTFORM
set -euo pipefail

image=$1
plattform=$2
name="fritzbot-test-${plattform//\//-}"

aufraeumen() {
    status=$?
    if [ "$status" -ne 0 ]; then
        echo "FEHLGESCHLAGEN, Protokoll des Containers:"
        docker logs --tail 50 "$name" 2>&1 || true
    fi
    docker rm --force --volumes "$name" >/dev/null 2>&1 || true
    exit "$status"
}
trap aufraeumen EXIT

# Wartet auf den HEALTHCHECK des Images. Emuliert dauert der Start deutlich länger.
warte_bis_gesund() {
    for _ in $(seq 90); do
        zustand=$(docker inspect --format '{{.State.Status}} {{.State.Health.Status}}' "$name")
        case $zustand in
            "running healthy") return 0 ;;
            exited*) break ;;
        esac
        sleep 2
    done
    echo "Container ist nicht gesund: $zustand"
    return 1
}

echo "== Start ohne Sonderrechte"
docker run --detach --name "$name" --platform "$plattform" \
    --cap-drop ALL --security-opt no-new-privileges:true "$image" >/dev/null
warte_bis_gesund

echo "== Architektur, Webinterface, Verschlüsselung und Sprachnachrichten"
docker exec --interactive --env PLATTFORM="$plattform" "$name" python - <<'PYTHON'
import io
import os
import platform
import urllib.request
import wave

from fritzbot.schluessel import Schluessel, mit_passwort_entschluesseln, mit_passwort_verschluesseln
from fritzbot.speicher import Speicher
from fritzbot.telegram import zu_sprachnachricht


def pruefe(was, ok):
    print("ok" if ok else "FEHLER", was, flush=True)
    if not ok:
        raise SystemExit(1)


erwartet = {"linux/amd64": "x86_64", "linux/arm64": "aarch64", "linux/arm/v7": "armv7l"}[os.environ["PLATTFORM"]]
# Unter einem 64-Bit-Kernel meldet auch ein 32-Bit-Container je nach Umgebung armv8l.
pruefe(f"Architektur {platform.machine()}", platform.machine().replace("armv8l", "armv7l") == erwartet)
pruefe("läuft nicht als root", os.getuid() != 0)

with urllib.request.urlopen("http://127.0.0.1:8080/", timeout=30) as antwort:
    pruefe("Webinterface zeigt die Ersteinrichtung", antwort.url.endswith("/einrichten") and antwort.status == 200)

paket = mit_passwort_verschluesseln(b"inhalt", "passwort")
pruefe("Exportverschlüsselung", mit_passwort_entschluesseln(paket, "passwort") == b"inhalt")

wav = io.BytesIO()
with wave.open(wav, "wb") as w:
    w.setnchannels(1)
    w.setsampwidth(2)
    w.setframerate(8000)
    w.writeframes(bytes(16000))
pruefe("Sprachnachricht", (zu_sprachnachricht(wav.getvalue()) or b"").startswith(b"OggS"))

speicher = Speicher(os.environ["DATENBANK"], Schluessel.laden(os.environ["SCHLUESSEL"]))
speicher.empfaenger_anlegen(
    speicher.ersten_benutzer_anlegen("test", "x"),
    name="Test",
    aktiv=False,
    imap_host="imap.example.com",
    imap_benutzer="u",
    imap_passwort="GEHEIM",
    telegram_token="GEHEIM",
    telegram_chat_id="1",
)
PYTHON

echo "== Neustart: Daten und Schlüssel bleiben erhalten"
docker restart "$name" >/dev/null
warte_bis_gesund
docker exec --interactive "$name" python - <<'PYTHON'
import os

from fritzbot.schluessel import Schluessel
from fritzbot.speicher import Speicher

(e,) = Speicher(os.environ["DATENBANK"], Schluessel.laden(os.environ["SCHLUESSEL"])).empfaenger()
if e.imap_passwort != "GEHEIM":
    raise SystemExit("Zugangsdaten nach dem Neustart nicht lesbar")
print("ok Zugangsdaten lesbar")
PYTHON

echo "== $plattform bestanden"
