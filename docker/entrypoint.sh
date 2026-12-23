#!/usr/bin/env bash
# Запускает llama-server с моделью и HTTP-сервис репетитора на порту 8000.
set -euo pipefail

python3 scripts/model.py --check

LLAMA_BIN="${LLAMA_BIN:-/app/llama-server}"
command -v "${LLAMA_BIN}" >/dev/null 2>&1 || LLAMA_BIN="$(command -v llama-server)"

"${LLAMA_BIN}" -m "${MODEL_PATH}" --host 127.0.0.1 --port 8081 \
  -t "${LLAMA_THREADS}" -c 4096 -np 1 --log-disable &
server=$!

# ждём, пока модель загрузится (лимит по ТЗ — 60 секунд)
for _ in $(seq 1 60); do
  kill -0 "$server"
  curl -sf http://127.0.0.1:8081/health >/dev/null && break
  sleep 1
done

curl -fsS http://127.0.0.1:8081/health >/dev/null || exit 1
exec python3 -m uvicorn app.server:app --host 0.0.0.0 --port 8000
