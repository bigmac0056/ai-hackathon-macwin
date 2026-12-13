#!/usr/bin/env bash
# Docker-бенч одной модели в лимитах ТЗ, не трогая repo/.
#   scripts/bench_model.sh <путь к .gguf> <метка> [csv внутри репо] [limit]
# Пример: scripts/bench_model.sh ~/Downloads/model.gguf v1-q8 data/check.csv
# Переменные: FEWSHOT_K (0), MAX_NEW_TOKENS (256), RAG (пусто = как в Dockerfile), PLATFORM (пусто = родная архитектура, linux/amd64 = эмуляция).
set -euo pipefail

GGUF="$1"; LABEL="$2"; CSV="${3:-data/check.csv}"; LIMIT="${4:-}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
WORK="$ROOT/work/$LABEL"
PORT="${PORT:-8000}"

rm -rf "$WORK" && mkdir -p "$WORK"
rsync -a --exclude .git "$ROOT/repo/" "$WORK/"
if [ "${USE_PATCHES:-1}" = 1 ] && [ -d "$ROOT/patches" ]; then rsync -a "$ROOT/patches/" "$WORK/"; echo "== с патчами из patches/"; fi
cp "$ROOT/synthetic/holdout_new_topics.csv" "$ROOT/synthetic/kb_test.csv" "$WORK/data/" 2>/dev/null || true
cp "$GGUF" "$WORK/models/model.gguf"

echo "== сборка образа ($LABEL)"
docker build ${PLATFORM:+--platform $PLATFORM} -q -t "ai-tutor:$LABEL" "$WORK" >/dev/null

docker rm -f "tutor-$LABEL" >/dev/null 2>&1 || true
docker run -d --name "tutor-$LABEL" ${PLATFORM:+--platform $PLATFORM} -p "$PORT:8000" \
  --cpuset-cpus=0-3 --cpus=4 --memory=8g --memory-swap=8g --read-only --tmpfs /tmp:size=512m \
  -e FEWSHOT_K="${FEWSHOT_K:-0}" -e MAX_NEW_TOKENS="${MAX_NEW_TOKENS:-256}" ${RAG:+-e RAG=$RAG} \
  "ai-tutor:$LABEL" >/dev/null
trap 'docker rm -f "tutor-$LABEL" >/dev/null 2>&1 || true; rm -f "$WORK/models/model.gguf"' EXIT

for i in $(seq 1 120); do
  curl -sf "localhost:$PORT/docs" >/dev/null && break; sleep 1
done
echo "== сервис поднялся за ${i} с"

cd "$WORK"
ARGS=(--url "http://localhost:$PORT" --csv "$CSV")
[ -n "$LIMIT" ] && ARGS+=(--limit "$LIMIT")
PYTHONDONTWRITEBYTECODE=1 python3 -m bench.run_bench "${ARGS[@]}" | grep -E "JSON|Утечк|Язык|Время|ERROR" || true
cp bench_results.json "$ROOT/reports/$LABEL-$(basename "$CSV" .csv).json"   # сразу, даже если дальше что-то упадёт
# образ read-only (как у жюри), поэтому скрипт и результаты передаём через stdin
docker exec -i "tutor-$LABEL" python3 -c "$(cat "$ROOT/scripts/tok_speed.py")" /dev/stdin < bench_results.json | tee tok_speed.txt || true

mkdir -p "$ROOT/reports"
cp BENCH_REPORT.md "$ROOT/reports/$LABEL-$(basename "$CSV" .csv).md"
cp bench_results.json "$ROOT/reports/$LABEL-$(basename "$CSV" .csv).json" 2>/dev/null || true
cp tok_speed.txt "$ROOT/reports/$LABEL-$(basename "$CSV" .csv).speed.txt" 2>/dev/null || true
echo "== отчёт: reports/$LABEL-$(basename "$CSV" .csv).md"
