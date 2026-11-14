#!/bin/bash
# Starts the voice agent and opens it in the browser.  bash start-mac.sh   (stop: Ctrl+C in this window)
cd "$(dirname "$0")"
URL="http://127.0.0.1:8000"

open_browser() { open -a "Google Chrome" "$URL" 2>/dev/null || open "$URL"; }

if lsof -ti tcp:8000 >/dev/null 2>&1; then
  echo "Port 8000 ist schon belegt - der Agent läuft vermutlich bereits. Öffne nur den Browser."
  open_browser
  exit 0
fi

( sleep 2; open_browser ) &
exec .venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
