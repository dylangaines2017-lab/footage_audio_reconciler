#!/bin/bash
# Double-click in Finder to launch the Footage Reconciler UI.
cd "$(dirname "$0")" || exit 1
if ! command -v ffmpeg >/dev/null 2>&1; then
  echo "ffmpeg is required. Install it with:  brew install ffmpeg"; read -r -p "Press Enter to close"; exit 1
fi
if [ ! -x .venv/bin/python ]; then
  echo "First run: setting up (one time)…"
  python3 -m venv .venv && .venv/bin/pip install -q -e . || { read -r -p "Setup failed. Press Enter"; exit 1; }
fi
exec .venv/bin/python -m footage_reconciler.web
