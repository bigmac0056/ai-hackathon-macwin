# Внутри контейнера: запускает llama-server с разными флагами на :8082 и меряет скорость на одних и тех же задачах.
import csv, json, os, subprocess, sys, time, statistics, requests
sys.path.insert(0, "/srv/tutor")
from app.tutor import build_messages, ANSWER_SCHEMA, Retriever
RETR = Retriever()   # как в сервисе: образец похожей задачи в промпте
rows = list(csv.DictReader(open("/tmp/check.csv")))
pick = [r for r in rows if r["language"] == "ru"][:10] + [r for r in rows if r["language"] == "kk"][:10]
SHOTS = {r["id"]: [e for e in [RETR.find(r)[0]] if e] for r in pick}
VARIANTS = json.loads(sys.argv[1])
for name, flags in VARIANTS:
    p = subprocess.Popen(["/usr/local/bin/llama-server", "-m", "/srv/tutor/models/model.gguf", "--host", "127.0.0.1",
                          "--port", "8082", "-c", "4096", "--log-disable"] + flags.split(), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(120):
        try:
            if requests.get("http://127.0.0.1:8082/health", timeout=1).ok: break
        except Exception: pass
        time.sleep(0.5)
    tot, gen, pp, ntok = [], [], [], []
    for i, r in enumerate([pick[0]] + pick):   # первый — прогрев
        body = {"messages": build_messages(r, SHOTS[r["id"]]), "temperature": 0, "max_tokens": 256, "cache_prompt": True,
                "chat_template_kwargs": {"enable_thinking": False},
                "response_format": {"type": "json_schema", "json_schema": {"name": "t", "schema": ANSWER_SCHEMA}}}
        t = time.time(); j = requests.post("http://127.0.0.1:8082/v1/chat/completions", json=body, timeout=120).json(); dt = time.time() - t
        if i == 0: continue
        tm = j["timings"]; tot.append(dt); gen.append(tm["predicted_per_second"]); pp.append(tm["prompt_ms"]); ntok.append(tm["predicted_n"])
    p.terminate(); p.wait()
    print(f"{name:28s} среднее {statistics.mean(tot):5.2f} с | генерация {statistics.median(gen):5.1f} ток/с | чтение задачи {statistics.median(pp):5.0f} мс | токенов {statistics.median(ntok):.0f}", flush=True)
