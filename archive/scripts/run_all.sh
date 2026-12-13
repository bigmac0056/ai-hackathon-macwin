#!/bin/bash
cd ~/Desktop/ai-hackathon/quant_exp
for m in orig emb_q4_0 emb_q3_k emb_q2_k; do
  docker rm -f qexp >/dev/null 2>&1
  docker run -d --name qexp -p 8001:8000 --cpuset-cpus=0-3 --cpus=4 --memory=8g --memory-swap=8g --read-only --tmpfs /tmp:size=512m \
    -v $PWD/$m.gguf:/srv/tutor/models/model.gguf:ro ai-tutor:latest >/dev/null
  for i in $(seq 1 90); do curl -sf localhost:8001/health >/dev/null && break; sleep 1; done
  for set in check holdout_new_topics; do
    (cd ../repo && python3 -m bench.run_bench --url http://localhost:8001 --csv data/$set.csv --examples 0 --out ../quant_exp/res_${m}_${set}.md) > log_${m}_${set}.txt 2>&1
  done
  echo "$m done"
done
docker rm -f qexp >/dev/null
echo ALL DONE
