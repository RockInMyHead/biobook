#!/bin/bash
set -euo pipefail

bridge_dir="$(cd -- "$(dirname -- "$0")" && pwd)"
venv="$HOME/Library/Application Support/BioLab Print Bridge/venv"
if ! command -v python3 >/dev/null || ! python3 -c 'import sys; sys.exit(sys.version_info < (3, 10))'; then
    echo "Install Python 3.10 or later from python.org, then run this script again." >&2
    exit 1
fi
if [[ ! -x "$venv/bin/python" ]]; then
    python3 -m venv "$venv"
fi
if ! "$venv/bin/python" -c 'from serial import Serial' 2>/dev/null; then
    "$venv/bin/python" -m pip --disable-pip-version-check install -r "$bridge_dir/requirements.txt"
fi
exec "$venv/bin/python" "$bridge_dir/bridge.py" "$@"
