# Entwicklung

[← Zurück zur Übersicht](../README.md)

```sh
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m unittest
.venv/bin/ruff check && .venv/bin/ruff format --check   # Fehlerquellen, Komplexität, Sicherheit, Stil
.venv/bin/vulture                                       # toter Code
.venv/bin/djlint fritzbot/templates --lint              # HTML-Vorlagen
.venv/bin/python -m fritzbot.vorschau mail.eml   # zeigt die Telegram-Nachricht zu einer Mail
```

Ein fertiges Image prüfst du so. Das Skript startet einen eigenen Container und entfernt ihn danach wieder:

```sh
docker build --platform linux/arm64 -t fritzbot-test .
tests/docker.sh fritzbot-test linux/arm64
```

Dieselben Prüfungen laufen bei jedem Push auf `main` und jedem Pull Request über GitHub Actions ([ci.yml](../.github/workflows/ci.yml)), das Image dabei für `linux/amd64`, `linux/arm64` und `linux/arm/v7`.
