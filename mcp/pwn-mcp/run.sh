#!/bin/sh
# PWN-MCP (ctf-debugger) launcher — path-independent.
# Resolves its own directory; uses ./.venv if present, else PWN_PYTHON or python3.
HERE=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
cd "$HERE" || exit 1
export PWN_SSH_HOST="${PWN_SSH_HOST:-kali-vm}"
PY="${PWN_PYTHON:-$HERE/.venv/bin/python}"
[ -x "$PY" ] || PY=python3
exec "$PY" -m src
