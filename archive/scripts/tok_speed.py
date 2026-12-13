"""Токены в секунду, как считает жюри: токены ответа (токенизатор модели) / время ответа,
медиана по ответам с корректным JSON. Запускается ВНУТРИ контейнера (там есть llama-server на :8081).
    python3 tok_speed.py bench_results.json
"""
import json
import statistics
import sys

import requests

data = json.load(open(sys.argv[1], encoding="utf-8"))
speeds, tokens = [], []
for a in data["answers"]:
    ans = a.get("answer") or {}
    if not ans.get("diagnosis") or not ans.get("hint_steps"):
        continue
    text = json.dumps(ans, ensure_ascii=False)
    n = len(requests.post("http://127.0.0.1:8081/tokenize", json={"content": text}, timeout=30).json()["tokens"])
    tokens.append(n)
    speeds.append(n / a["latency"])
if speeds:
    print(f"Токены/с (медиана по {len(speeds)} ответам с JSON): {statistics.median(speeds):.1f} | "
          f"токенов в ответе: медиана {statistics.median(tokens):.0f}")
else:
    print("Нет ответов с корректным JSON — токены/с не посчитать")
