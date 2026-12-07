#!/bin/bash
# Double-click this file in Finder to start Footage Reconciler.
# A Terminal window opens and stays open while the app runs. Close it to quit.

cd "$(dirname "$0")" || exit 1
# Find tools installed by Homebrew, even if Terminal isn't set up for it.
export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"

stop() {
  echo
  echo "$1"
  echo
  read -r -p "Press Enter to close this window."
  exit 1
}

echo "=============================================="
echo "  Footage Reconciler"
echo "=============================================="

if ! command -v ffmpeg >/dev/null 2>&1; then
  stop "ffmpeg isn't installed, and the app needs it to read audio.
Install it by following step 2 of the README (\"brew install ffmpeg\"), then double-click this file again."
fi

if ! python3 -c 'import sys; sys.exit(sys.version_info < (3, 10))' >/dev/null 2>&1; then
  stop "Python 3.10 or newer isn't installed.
Install it by following step 2 of the README (\"brew install python\"), then double-click this file again."
fi

# One-time setup, which is redone automatically if it's missing or broken
# (for example after this folder has been moved).
if ! .venv/bin/python -c 'import numpy, ctranslate2, tokenizers, huggingface_hub, Vision, Quartz' >/dev/null 2>&1; then
  echo
  echo "Setting up for first use. This needs an internet connection and takes about a minute…"
  rm -rf .venv
  python3 -m venv .venv && .venv/bin/pip install --quiet --disable-pip-version-check -e . \
    || stop "Setup failed. Check your internet connection and try again.
If it keeps failing, see \"Troubleshooting\" in the README."
  echo "Setup complete."
fi

echo
echo "Starting… a page will open in your web browser."
echo "Keep this window open while you use the app. Close it (or press Control+C) to quit."
echo
exec .venv/bin/python -m footage_reconciler.web
