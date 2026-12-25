#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

if ! command -v python3 >/dev/null 2>&1; then
  echo "Python 3 is required." >&2
  exit 1
fi

if [ ! -x ".venv/bin/overmind-browser" ]; then
  python3 -m venv .venv
  .venv/bin/python -m pip install --upgrade pip
  .venv/bin/python -m pip install -e ".[browser]"
  .venv/bin/playwright install chromium
fi

if ! .venv/bin/python -c "import playwright" >/dev/null 2>&1; then
  .venv/bin/python -m pip install -e ".[browser]"
fi
# Idempotent: also repairs an interrupted or manually removed Chromium download.
.venv/bin/playwright install chromium

mkdir -p .overmind
if pgrep -f '[o]vermind-browser' >/dev/null 2>&1; then
  echo "OVERMIND-BROWSER appears to be running already."
  echo "Recent server output:"
  tail -n 20 .overmind/server.log 2>/dev/null || true
  exit 0
fi

nohup .venv/bin/overmind-browser > .overmind/server.log 2>&1 </dev/null &
sleep 1
if ! kill -0 "$!" 2>/dev/null; then
  echo "Server did not stay running. Log:"
  cat .overmind/server.log
  exit 1
fi

echo "OVERMIND-BROWSER is running on port 8765."
echo "Copy the pairing code below into the Android app. Keep it private."
cat .overmind/server.log
