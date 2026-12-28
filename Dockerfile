FROM python:3.13-slim

# opusenc wandelt Anrufbeantworter-Aufnahmen in Telegram-Sprachnachrichten um.
RUN apt-get update \
    && apt-get install -y --no-install-recommends opus-tools tzdata \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY fritzbot fritzbot

RUN useradd --uid 1000 --no-create-home bot && install -d -o bot -g bot -m 700 /data
USER bot
VOLUME /data

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 DATENBANK=/data/fritzbot.db WEB_HOST=0.0.0.0 PORT=8080
EXPOSE 8080
HEALTHCHECK --interval=60s --timeout=10s --start-period=30s --start-interval=2s \
    CMD ["python", "-c", "import os, urllib.request; urllib.request.urlopen(f'http://127.0.0.1:{os.environ[\"PORT\"]}/gesund', timeout=5)"]
CMD ["python", "-m", "fritzbot"]
