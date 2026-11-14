#!/bin/bash
# One-time setup on the Mac. In Terminal, inside the project folder:  bash setup-mac.sh
set -e
cd "$(dirname "$0")"

# Python 3.10+ (macOS only ships 3.9 -> python.org or Homebrew)
PY=""
for c in python3.13 python3.12 python3.11 python3.10 python3; do
  if command -v "$c" >/dev/null 2>&1 &&
     "$c" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' 2>/dev/null; then
    PY="$c"
    break
  fi
done
if [ -z "$PY" ]; then
  echo "Python 3.10 oder neuer fehlt. Installieren: https://www.python.org/downloads/macos/"
  exit 1
fi
echo "Python: $("$PY" --version)"

# Own virtual environment for this project (a .venv copied from Windows would not work)
if [ ! -x .venv/bin/python ]; then
  rm -rf .venv
  "$PY" -m venv .venv
fi
.venv/bin/python -m pip install --upgrade pip -q
.venv/bin/python -m pip install -r requirements.txt -q
echo "Pakete installiert."

# API keys: reuse the two keys from BOSS AI on this Mac if it exists, otherwise ask for them
if [ ! -f .env ]; then
  SRC=$(find "$HOME/Desktop" "$HOME/Downloads" -maxdepth 4 -path "*call-assistant/.env" 2>/dev/null | head -n 1)
  if [ -n "$SRC" ]; then
    { grep -E '^(ANTHROPIC_API_KEY|DEEPGRAM_API_KEY)=' "$SRC" || true; } | tr -d '\r' > .env
    echo "ELEVENLABS_API_KEY=" >> .env
    echo "API-Keys aus BOSS AI übernommen ($SRC)."
  else
    cp .env.example .env
  fi
fi
if ! grep -qE '^ANTHROPIC_API_KEY=.+' .env || ! grep -qE '^DEEPGRAM_API_KEY=.+' .env; then
  echo "Bitte ANTHROPIC_API_KEY und DEEPGRAM_API_KEY in .env eintragen (öffnet sich jetzt), speichern,"
  echo "dann:  bash start-mac.sh"
  open -e .env
  exit 0
fi

.venv/bin/python -m pytest -q
echo ""
echo "Fertig. Starten mit:  bash start-mac.sh"
