"""Generate the compact, read-only browser dataset from the full benchmark."""
import json
from pathlib import Path

root = Path(__file__).resolve().parents[1]
source = json.loads((root / "bench/results/v4-v5.json").read_text())
rows = []
for old, new in zip(source["results"]["v4"], source["results"]["v5"], strict=True):
    assert old["row"] == new["row"]
    row = {k: new["row"][k] for k in ("id", "subject", "language", "task", "student_answer", "correct_answer")}
    row["dataset"] = new["ds"]
    for record in (old, new):
        row[record["version"]] = dict(record["ans"], seconds=round(record["sec"], 2))
    rows.append(row)
assert len(rows) == len({r["id"] for r in rows}) == 160
(root / "app/static/examples.json").write_text(
    json.dumps({"summary": source["summary"], "rows": rows}, ensure_ascii=False, separators=(",", ":")) + "\n"
)
