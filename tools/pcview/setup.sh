#!/usr/bin/env bash
# pcview - Einrichtung (Linux/macOS). Windows: siehe README.md
set -euo pipefail
cd "$(dirname "$0")"
python3 -m venv .venv
./.venv/bin/pip install --upgrade pip
./.venv/bin/pip install -r requirements.txt
echo
echo "Fertig. Test:"
echo "  ./.venv/bin/python pcview.py info DEINE_WOLKE.laz --auto-rotate"
