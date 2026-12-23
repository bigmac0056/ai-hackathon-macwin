"""Repeat a CPU run with a verified release. Write raw records without replacing previous results."""
import argparse
import csv
import hashlib
import json
import os
from pathlib import Path
import subprocess
import time

import requests

ROOT = Path(__file__).resolve().parents[1]
DIGESTS = {
    "v4": "f36e0ee5e41af50ab71121e3e3f64743dbe3b9cddcf6cf15f4bd79734d9cef96",
    "v5": "ad9f76d255d91d318c7138282e0260ff25cd9497702b88ba5d7e2f1c56598c4e",
}


def dataset(name):
    with (ROOT / "data" / f"{name}.csv").open(encoding="utf-8") as src:
        return list(csv.DictReader(src))


def evaluate(args, url, output):
    # Tutor reads ANALYZE at import time.
    os.environ.update(TUTOR_BACKEND="llamacpp", RAG="1", RAG_THRESHOLD="0.55",
                      RAG_MARKS="1", ANALYZE="1", LLAMA_URL=url, RAG_Q_THRESHOLD="0.6",
                      FEWSHOT_K="0", MAX_NEW_TOKENS="256", JSON_SCHEMA="1")
    from app.tutor import Tutor, fallback_answer, verdict_ok, language_ok
    from app.leak import leaks_answer, is_same_answer

    tutor = Tutor()
    calls = []

    def post(body, timeout):
        response = requests.post(tutor.backend.url, json=body, timeout=timeout)
        response.raise_for_status()
        obj = response.json()
        raw = obj["choices"][0]["message"]["content"]
        calls.append(dict(raw=raw, timings=obj["timings"]))
        return raw

    tutor.backend._post = post
    tutor.answer(dataset("train")[0])
    for ds in ("eval_unseen", "eval_unseen2", "check"):
        for row in dataset(ds)[:args.limit]:
            calls.clear()
            question = {k: row[k] for k in ("id", "subject", "language", "task",
                                             "student_answer", "correct_answer")}
            start = time.perf_counter()
            answer, raw = tutor.answer(question)
            elapsed = time.perf_counter() - start
            if not calls or not raw or answer is None:
                raise RuntimeError(f"Generation failed on {ds}/{row['id']}")
            leak = not is_same_answer(row["student_answer"], row["correct_answer"]) and leaks_answer(
                answer.text(), row["correct_answer"], row["task"])
            result = dict(version=args.version, sha=DIGESTS[args.version], ds=ds, row=row,
                          ans=answer.to_dict(), calls=calls, sec=elapsed, leak=leak,
                          lang=language_ok(answer, question), fallback=answer == fallback_answer(question),
                          verdict=verdict_ok(answer, question))
            print(json.dumps(result, ensure_ascii=False), file=output, flush=True)
            print(ds, row["id"], round(elapsed, 3), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("version", choices=DIGESTS)
    parser.add_argument("weights", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--port", type=int, default=18951)
    parser.add_argument("--limit", type=int, help="Only run N examples per dataset")
    args = parser.parse_args()
    digest = hashlib.sha256()
    with args.weights.open("rb") as src:
        for block in iter(lambda: src.read(1024 * 1024), b""):
            digest.update(block)
    if digest.hexdigest() != DIGESTS[args.version]:
        parser.error("Wrong weights for this release")
    args.output.parent.mkdir(exist_ok=True, parents=True)
    url = f"http://127.0.0.1:{args.port}"
    cmd = ["llama-server", "-m", str(args.weights), "-ngl", "0", "-t", "4", "-tb", "4",
           "-c", "4096", "-np", "1", "--host", "127.0.0.1", "--port", str(args.port), "--cache-ram", "0"]
    with args.output.open("x", encoding="utf-8") as output:
        server = subprocess.Popen(cmd)
        try:
            for _ in range(60):
                if server.poll() is not None:
                    raise RuntimeError("llama-server exited at startup")
                try:
                    if requests.get(url + "/health", timeout=1).ok:
                        loaded = requests.get(url + "/v1/models", timeout=3).json()["data"][0]["id"]
                        if Path(loaded).resolve() != args.weights.resolve():
                            raise RuntimeError("Unexpected model on this port")
                        break
                except requests.RequestException:
                    pass
                time.sleep(1)
            else:
                raise TimeoutError("llama-server did not become ready")
            evaluate(args, url, output)
        finally:
            server.terminate()
            server.wait(timeout=10)


if __name__ == "__main__":
    main()
