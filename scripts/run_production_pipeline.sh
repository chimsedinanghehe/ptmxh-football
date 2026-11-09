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

"$PYTHON_BIN" -m football_kg.cli crawl wikipedia --limit "${CRAWL_LIMIT:-30}" --resume
"$PYTHON_BIN" -m football_kg.cli preprocess --input data/raw/wikipedia
"$PYTHON_BIN" -m football_kg.cli extract structured
"$PYTHON_BIN" -m football_kg.cli extract text --rules config/rules
"$PYTHON_BIN" -m football_kg.cli infer social
"$PYTHON_BIN" -m football_kg.cli validate
"$PYTHON_BIN" -m football_kg.cli export graph --format csv
"$PYTHON_BIN" -m football_kg.cli analyze stats
