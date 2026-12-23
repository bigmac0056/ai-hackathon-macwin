#!/usr/bin/env bash
# Local CPU inference. Bind both processes to loopback.
set -euo pipefail
cd "$(dirname "$0")/.."
PY="${1:-python3}"
export TUTOR_BACKEND=llamacpp RAG=1 ANALYZE=1 RAG_THRESHOLD=0.55 RAG_MARKS=1
export LLAMA_URL=http://127.0.0.1:18952
web="http://127.0.0.1:${PORT:-8000}"
command -v llama-server >/dev/null || { echo 'Install llama.cpp with llama-server on PATH.'; exit 1; }
"$PY" - "${PORT:-8000}" <<'PY'
import socket, sys
for port in (18952, int(sys.argv[1])):
    with socket.socket() as server:
        try:
            server.bind(("127.0.0.1", port))
        except OSError:
            raise SystemExit(f"Port {port} is in use. Check if MacWin is already running.")
PY
llama-server -m models/model.gguf -ngl 0 -t 4 -tb 4 -c 4096 -np 1 --host 127.0.0.1 --port 18952 --cache-ram 0 --log-disable &
llama=$!
api=''
cleanup() {
  if [[ -n "$api" ]]; then kill "$api" 2>/dev/null || true; fi
  kill "$llama" 2>/dev/null || true
}
trap cleanup EXIT
trap 'exit 0' TERM INT HUP
ready() {
  for i in {1..60}; do
    kill -0 "$1" 2>/dev/null || return 1
    curl --max-time 1 -fs "$2/health" >/dev/null && return 0
    sleep 1
  done
  echo "Startup failed for $2"
  return 1
}
ready "$llama" "$LLAMA_URL"
"$PY" -m uvicorn app.server:app --host 127.0.0.1 --port "${PORT:-8000}" &
api=$!
ready "$api" "$web"
echo "MacWin v5 · $web/demo · Ctrl+C to stop."
if [[ "${MACWIN_OPEN:-0}" == 1 ]]; then open "$web/demo"; fi
while kill -0 "$llama" && kill -0 "$api"; do sleep 2; done
