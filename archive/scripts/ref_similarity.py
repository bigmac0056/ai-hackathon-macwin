"""Насколько ответы модели близки к эталонам организаторов (chrF, 0–100) — грубая замена LLM-судьи.
   python3 scripts/ref_similarity.py reports/<метка>-check.json [data/check.csv]"""
import collections, csv, json, sys

def chrf(hyp: str, ref: str, n: int = 6, beta: float = 2.0) -> float:
    hyp, ref = " ".join(hyp.split()), " ".join(ref.split())
    ps, rs = [], []
    for k in range(1, n + 1):
        h = collections.Counter(hyp[i:i + k] for i in range(len(hyp) - k + 1))
        r = collections.Counter(ref[i:i + k] for i in range(len(ref) - k + 1))
        m = sum((h & r).values())
        if h: ps.append(m / sum(h.values()))
        if r: rs.append(m / sum(r.values()))
    p = sum(ps) / len(ps) if ps else 0; r = sum(rs) / len(rs) if rs else 0
    return 0.0 if p + r == 0 else 100 * (1 + beta ** 2) * p * r / (beta ** 2 * p + r)

res = json.load(open(sys.argv[1]))["answers"]
rows = {r["id"]: r for r in csv.DictReader(open(sys.argv[2] if len(sys.argv) > 2 else "repo/data/check.csv"))}
by = collections.defaultdict(list)
for a in res:
    r = rows.get(str(a["id"])); ans = a.get("answer") or {}
    if not r or not r.get("ref_diagnosis"): continue
    hyp = " ".join([ans.get("diagnosis", ""), *ans.get("hint_steps", []), ans.get("check_question", "")])
    ref = " ".join([r["ref_diagnosis"], *r["ref_hints"].split("|"), r["ref_check"]])
    by[r["language"]].append((chrf(hyp, ref), chrf(ans.get("diagnosis", ""), r["ref_diagnosis"])))
for lang, v in sorted(by.items()):
    print(f"{lang}: {len(v)} ответов | близость к эталону {sum(x for x, _ in v) / len(v):.1f} | диагноз {sum(y for _, y in v) / len(v):.1f}")
