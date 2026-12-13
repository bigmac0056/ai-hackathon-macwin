#!/bin/bash
# $1 = имя прогона, $2 = файл модели (в quant_exp), остальное — -e ПЕРЕМЕННАЯ=значение
name=$1; model=$2; shift 2
cd ~/Desktop/ai-hackathon/v2
docker rm -f qexp >/dev/null 2>&1
docker run -d --name qexp -p 8001:8000 --cpuset-cpus=0-3 --cpus=4 --memory=8g --memory-swap=8g --read-only --tmpfs /tmp:size=512m \
  -v ~/Desktop/ai-hackathon/quant_exp/$model:/srv/tutor/models/model.gguf:ro "$@" ai-tutor:latest >/dev/null
for i in $(seq 1 90); do curl -sf localhost:8001/health >/dev/null && break; sleep 1; done
(cd code && python3 -m bench.run_bench --url http://localhost:8001 --csv ../eval_unseen.csv --examples 0 --out ../out_$name.json) > log_$name.txt 2>&1
docker rm -f qexp >/dev/null
echo "$name done"
