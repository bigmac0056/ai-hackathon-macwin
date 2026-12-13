# Задание: проверить решение хакатона на Windows-компьютере (x86) в условиях жюри

Ты помогаешь команде ИИ-хакатона. Наше решение — Docker-образ ИИ-репетитора (Qwen3.5-0.8B + LoRA, GGUF Q4_0, llama.cpp на CPU). Жюри запускает его на сервере с 4 ядрами и 8 ГБ памяти без интернета, модель процессора не фиксирована. Мы всё проверяли на Mac (ARM). Нужен замер на этом компьютере (скорее всего x86): собирается ли образ, качество и скорость.

## Правила
- Ничего не коммить и не пушь в репозиторий, не меняй файлы репозитория: только клонируй и запускай.
- Перед установкой программ спроси пользователя. Docker Desktop, Git и Python пользователь ставит сам.
- Ничего не удаляй, кроме созданного тобой контейнера `tutor-test` и образа `ai-tutor:test` в конце.
- Работай в Git Bash (так удобнее), пути пиши в стиле `/c/Users/...`.

## Шаги

1. **Проверь окружение и запиши в отчёт:**
   - `docker version`, `git --version`, `python --version`;
   - модель процессора: `wmic cpu get name` или `powershell -c "Get-CimInstance Win32_Processor | Select Name,NumberOfCores,NumberOfLogicalProcessors"`;
   - сколько памяти и ядер видит Docker: `docker info | grep -E "CPUs|Total Memory|Architecture"`.

   Если Docker видит меньше 8 ГБ памяти или меньше 4 ядер, напиши об этом в отчёте: замер всё равно делаем, но с этой пометкой.

2. **Склонируй репозиторий:**
   ```bash
   cd ~ && git clone https://github.com/bigmac0056/ai-hackathon-macwin && cd ai-hackathon-macwin && git log --oneline -1
   ```

3. **Скачай модель из релиза** (≈480 МБ), так же как это сделает жюри:
   ```bash
   mkdir -p models && curl -L -o models/model.gguf https://github.com/bigmac0056/ai-hackathon-macwin/releases/download/v1.0/model.gguf && sha256sum models/model.gguf
   ```
   Если скачать не получилось, спроси пользователя, где лежит файл `model.gguf`, и скопируй его в `models/model.gguf`.
   Ожидается `f36e0ee5e41af50ab71121e3e3f64743dbe3b9cddcf6cf15f4bd79734d9cef96`. Если сумма другая, остановись и скажи пользователю.

4. **Собери образ:**
   ```bash
   docker build -t ai-tutor:test .
   ```
   Это обязательно должно пройти. Если сборка упала, пришли полный текст ошибки: это главное, что мы проверяем.

5. **Запусти контейнер точно как жюри:**
   ```bash
   docker rm -f tutor-test 2>/dev/null; docker run -d --name tutor-test -p 8000:8000 --cpuset-cpus=0-3 --cpus=4 --memory=8g --memory-swap=8g --read-only --tmpfs /tmp:size=512m ai-tutor:test
   ```
   Подожди, пока `curl -s localhost:8000/health` не вернёт `{"status":"ok"}` (до 60 с). Запиши, за сколько секунд сервис поднялся.

6. **Бенч на полном `data/check.csv` (100 задач):**
   ```bash
   pip install requests
   python -m bench.run_bench --url http://localhost:8000 --csv data/check.csv
   ```
   Запиши строки «Корректный JSON», «Утечки ответа», «Язык записи соблюдён», «Время ответа».

7. **Токены в секунду, как считает жюри.** Создай файл `tok_speed.py` вне репозитория, например в `~/tok_speed.py`:
   ```python
   import json, statistics, sys, requests
   data = json.load(sys.stdin)
   speeds, tokens = [], []
   for a in data["answers"]:
       ans = a.get("answer") or {}
       if not ans.get("diagnosis") or not ans.get("hint_steps"):
           continue
       n = len(requests.post("http://127.0.0.1:8081/tokenize", json={"content": json.dumps(ans, ensure_ascii=False)}, timeout=30).json()["tokens"])
       tokens.append(n); speeds.append(n / a["latency"])
   print(f"Токены/с (медиана по {len(speeds)} ответам): {statistics.median(speeds):.1f} | токенов в ответе: медиана {statistics.median(tokens):.0f}")
   ```
   Запусти его внутри контейнера, передав результаты через stdin. Файловая система контейнера read-only, поэтому `docker cp` не подойдёт:
   ```bash
   docker exec -i tutor-test python3 -c "$(cat ~/tok_speed.py)" < bench_results.json
   ```

8. **Близость к эталону.** Создай `~/ref_similarity.py`:
   ```python
   import collections, csv, json, sys
   def chrf(h, r, n=6, beta=2.0):
       h, r = " ".join(h.split()), " ".join(r.split()); ps, rs = [], []
       for k in range(1, n + 1):
           a = collections.Counter(h[i:i + k] for i in range(len(h) - k + 1)); b = collections.Counter(r[i:i + k] for i in range(len(r) - k + 1))
           m = sum((a & b).values())
           if a: ps.append(m / sum(a.values()))
           if b: rs.append(m / sum(b.values()))
       p = sum(ps) / len(ps) if ps else 0; q = sum(rs) / len(rs) if rs else 0
       return 0.0 if p + q == 0 else 100 * (1 + beta ** 2) * p * q / (beta ** 2 * p + q)
   res = json.load(open("bench_results.json", encoding="utf-8"))["answers"]
   rows = {r["id"]: r for r in csv.DictReader(open("data/check.csv", encoding="utf-8"))}
   by = collections.defaultdict(list)
   for a in res:
       r = rows.get(str(a["id"])); ans = a.get("answer") or {}
       if not r: continue
       hyp = " ".join([ans.get("diagnosis", ""), *ans.get("hint_steps", []), ans.get("check_question", "")])
       ref = " ".join([r["ref_diagnosis"], *r["ref_hints"].split("|"), r["ref_check"]])
       by[r["language"]].append(chrf(hyp, ref))
   for lang, v in sorted(by.items()):
       print(f"{lang}: {len(v)} ответов, близость к эталону {sum(v) / len(v):.1f}")
   ```
   ```bash
   python ~/ref_similarity.py
   ```
   На Mac получилось около 99,7 для kk и около 99,8 для ru. Сравни.

9. **Долгий прогон, как у жюри (у них 500 задач подряд).** Прогони бенч ещё 2 раза подряд, не перезапуская контейнер, и во время прогона раз в 10–20 секунд смотри память:
   ```bash
   docker stats --no-stream tutor-test
   ```
   Запиши максимум памяти. В конце проверь, что контейнер не убит по памяти:
   ```bash
   docker inspect tutor-test --format '{{.State.OOMKilled}}'
   ```
   На Mac память держалась около 1 ГБ.

10. **Убери за собой:**
   ```bash
   docker rm -f tutor-test && docker rmi ai-tutor:test
   ```
   Репозиторий и модель оставь.

## Отчёт

Создай `~/REPORT_WINDOWS.md` и покажи его пользователю целиком. Формат:

```
# Проверка на Windows
Процессор: … (ядер …, потоков …) | Docker видит: CPUs …, память … | Архитектура: …
Коммит: …  | SHA-256 модели совпал: да/нет
Сборка образа: прошла / ошибка (текст)
Сервис поднялся за: … с

| Прогон | JSON | Утечки | Язык | Среднее время | p95 | Токены/с |
|---|---|---|---|---|---|---|
| check.csv №1 | | | | | | |
| check.csv №2 | | | | | | — |
| check.csv №3 | | | | | | — |

Близость к эталону: kk …, ru …
Память: максимум … ; OOMKilled: …
Замечания: (всё необычное: предупреждения при сборке, ошибки в логах контейнера `docker logs tutor-test`, медленные ответы > 10 с)
```
