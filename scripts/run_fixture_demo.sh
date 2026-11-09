#!/usr/bin/env bash
set -euo pipefail
if command -v python >/dev/null 2>&1; then
  PYTHON_BIN=python
elif command -v python.exe >/dev/null 2>&1; then
  PYTHON_BIN=python.exe
else
  echo "Python was not found on PATH" >&2
  exit 127
fi
"$PYTHON_BIN" -m football_kg.cli demo fixture --output outputs/demo
