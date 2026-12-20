#!/bin/bash
# One-time setup on your Mac. In Terminal:   bash setup_mac.sh (from inside this folder)
set -e
cd "$(dirname "$0")"

echo "== 1/4 finding Python"
PY=""
for c in python3.12 python3.13 python3.11 python3.14 python3.10 python3; do
  if command -v "$c" >/dev/null 2>&1 && "$c" -c 'import sys; sys.exit(0 if (3,9) <= sys.version_info[:2] <= (3,14) else 1)' 2>/dev/null; then
    PY="$c"; break
  fi
done
if [ -z "$PY" ]; then
  echo "No usable Python found (need 3.9 to 3.14)."
  echo "Install it from https://www.python.org/downloads/macos/ (pick 3.12 or 3.13), then run this again."
  exit 1
fi
echo "using $("$PY" --version)"

echo "== 2/4 installing the brain's libraries (a few minutes, about 1 GB)"
"$PY" -m venv venv
venv/bin/pip install --quiet --upgrade pip
venv/bin/pip install --quiet -r requirements.txt

echo "== 3/4 downloading the dog's voice (60 MB)"
if [ ! -f models/en_US-lessac-medium.onnx ]; then
  venv/bin/python -m piper_tts.download_voices en_US-lessac-medium --data-dir models 2>/dev/null \
    || venv/bin/python -m piper.download_voices en_US-lessac-medium --data-dir models
fi

echo "== 4/4 password for the dog link, and your API key file"
[ -f dog/token.txt ] || venv/bin/python -c "import secrets; print(secrets.token_hex(24))" > dog/token.txt
[ -f .env ] || cp .env.example .env
chmod +x *.sh dog/*.sh

echo
echo "Setup finished."
if grep -q "paste-your-key-here" .env; then
  echo "LAST STEP: a file is opening in TextEdit. Replace paste-your-key-here with your Claude API key"
  echo "(platform.claude.com > API keys), save and close it. Then run:   ./test_on_mac.sh"
  open -e .env 2>/dev/null || echo "(open the file .env in this folder with any text editor)"
else
  echo "Run:   ./test_on_mac.sh"
fi
