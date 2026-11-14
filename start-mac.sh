#!/bin/bash
# Starts the voice agent and opens it in the browser.  bash start-mac.sh   (stop: Ctrl+C in this window)
# First start in a new folder: sets up the Python environment automatically (1-2 minutes).
cd "$(dirname "$0")"
URL="http://127.0.0.1:8000"

open_browser() { open -a "Google Chrome" "$URL" 2>/dev/null || open "$URL"; }

if [ ! -x .venv/bin/python ]; then
  echo "Erster Start in diesem Ordner: richte die Python-Umgebung ein (1-2 Minuten) ..."
  bash setup-mac.sh || { echo "Einrichtung fehlgeschlagen - bitte die Ausgabe oben an Claude schicken."; exit 1; }
  if ! grep -qE '^DEEPGRAM_API_KEY=.+' .env 2>/dev/null; then
    echo "Es fehlen noch API-Keys in .env - danach erneut:  bash start-mac.sh"
    exit 1
  fi
fi

# An older server of this project still running would keep serving the OLD code -> stop it first.
PID=$(lsof -ti tcp:8000 -sTCP:LISTEN 2>/dev/null | head -n 1)
if [ -n "$PID" ]; then
  if ps -p "$PID" -o command= | grep -q "app.main:app"; then
    echo "Eine ältere Instanz des Agenten läuft noch (PID $PID) - wird beendet und neu gestartet."
    kill "$PID"
    sleep 1
  else
    echo "Port 8000 ist von einem anderen Programm belegt:"
    ps -p "$PID" -o command=
    exit 1
  fi
fi

echo "Ordner: $(pwd)"
( sleep 2; open_browser ) &
exec .venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
