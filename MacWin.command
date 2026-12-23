#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"
export PORT=18005 MACWIN_OPEN="${MACWIN_OPEN:-1}"
PY=.venv/bin/python
if [[ ! -x "$PY" ]]; then
  if command -v uv >/dev/null; then
    uv venv .venv --python 3.10
    uv pip install --python "$PY" -r requirements.txt
  else
    python3 -m venv .venv
    "$PY" -m pip install -r requirements.txt
  fi
fi
"$PY" scripts/model.py
exec bash scripts/serve.sh "$PY"
