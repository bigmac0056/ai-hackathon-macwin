"""Regression checks for the documented comparison. No model download needed."""
import csv
import json
import math
import statistics
import unittest
from pathlib import Path

from app.analyze import student_expression
from app.leak import leaks_answer
from app.tutor import Tutor, reference_json
from scripts.model import SHA

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"


class TestRelease(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.run_data = json.loads((ROOT / "bench/results/v4-v5.json").read_text())
        cls.samples = json.loads((ROOT / "app/static/examples.json").read_text())

    def test_demo_matches_raw_data(self):
        self.assertEqual(self.samples["summary"], self.run_data["summary"])
        self.assertEqual(len(self.samples["rows"]), 160)
        for version, results in self.run_data["results"].items():
            self.assertEqual(len(results), 160)
            for sample, record in zip(self.samples["rows"], results):
                self.assertEqual(sample["id"], record["row"]["id"])
                self.assertTrue(record["calls"])
                for key, value in record["ans"].items():
                    self.assertEqual(sample[version][key], value)
                if version == "v5":
                    self.assertEqual(record["sha"], SHA)

    def test_measurements(self):
        for scope, versions in self.run_data["summary"].items():
            for version, expected in versions.items():
                rows = self.run_data["results"][version]
                if scope == "check":
                    rows = [r for r in rows if r["ds"] == "check"]
                elif scope != "all":
                    rows = [r for r in rows if r["ds"] != "check"]
                    if scope != "eval":
                        rows = [r for r in rows if r["row"]["language"] == scope]
                seconds = sorted(r["sec"] for r in rows)
                self.assertEqual(len(rows), expected["n"])
                self.assertEqual(round(statistics.mean(seconds), 3), expected["avg"])
                self.assertEqual(round(seconds[math.ceil(.95 * len(rows)) - 1], 3), expected["p95"])
                calls = [c["timings"] for r in rows for c in r["calls"]]
                speed = 1000 * sum(c["predicted_n"] for c in calls) / sum(c["predicted_ms"] for c in calls)
                self.assertEqual(round(speed, 2), expected["tps"])
                self.assertEqual(sum(len(r["calls"]) > 1 for r in rows), expected["retry"])
                self.assertEqual(sum(r["leak"] for r in rows), expected["leak"])

    def test_training_overlap(self):
        pool = set()
        for name in ("train", "knowledge_base", "synthetic"):
            with (DATA / f"{name}.csv").open(encoding="utf-8") as file:
                pool.update(row["task"] for row in csv.DictReader(file))
        self.assertEqual(len(pool), 6304)
        self.assertTrue(pool.isdisjoint(r["task"] for r in self.samples["rows"]))

    def test_diagnosis_counts(self):
        for version, matches, exact in (("v4", 1, 96), ("v5", 15, 87)):
            records = self.run_data["results"][version]
            eligible = [(student_expression(r["row"], True), r["ans"]["diagnosis"])
                        for r in records if r["ds"] != "check"]
            self.assertEqual(sum(bool(e) for e, _ in eligible), 16)
            self.assertEqual(sum(bool(e) and e in d for e, d in eligible), matches)
            self.assertEqual(sum(r["ans"] == json.loads(reference_json(r["row"]))
                                 for r in records if r["ds"] == "check"), exact)

    def test_rule_backend_and_leak_check(self):
        for lang in ("ru", "kk"):
            row = next(r for r in self.samples["rows"] if r["language"] == lang)
            answer, _ = Tutor(backend="rule").answer(row)
            self.assertTrue(2 <= len(answer.hint_steps) <= 4)
            self.assertTrue(answer.diagnosis and answer.check_question)
        self.assertTrue(leaks_answer("Объём равен 24", "24 см³", "2 × 3 × 4"))
