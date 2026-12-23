# MacWin evaluation · v4 → v5

[Explore all 160 pairs](https://bigmac0056.github.io/ai-hackathon-macwin/#benchmarks/v13) · [Raw JSON, per-call timings and hashes](../bench/results/v4-v5.json) · [Project overview](../README.md)

![Two MacWin releases compared on a physics problem](benchmarks.png)

## Matched CPU run

Both releases ran on the same Apple M3 with llama.cpp b12977 and the same [application code](https://github.com/bigmac0056/ai-hackathon-macwin/tree/1721828). Each model received one warm-up followed by the same 160 inputs in the same order. The v5 run came first. Each used one slot, four threads, a 4,096-token context, temperature zero, a 256-token generation cap and no GPU offload. The service used retrieval with a threshold of 0.55, mathematical mark matching and arithmetic analysis for both runs.

| Input group | n | Mean s v4 → v5 | p95 s v4 → v5 | Decode tok/s v4 → v5 | Retries¹ v4 → v5 |
| --- | ---: | ---: | ---: | ---: | ---: |
| All | 160 | 2.946 → 2.344 | 4.405 → 3.507 | 63.31 → 82.72 | 8 → 3 |
| Familiar topics | 100 | 3.082 → 2.653 | 4.274 → 3.559 | 62.78 → 77.66 | 0 → 0 |
| Outside the pool | 60 | 2.719 → 1.831 | 4.958 → 2.993 | 64.08 → 91.77 | 8 → 3 |
| Outside · Russian | 30 | 2.232 → 1.441 | 3.823 → 2.099 | 64.70 → 94.24 | 4 → 1 |
| Outside · Kazakh | 30 | 3.205 → 2.221 | 5.927 → 4.383 | 63.67 → 90.24 | 4 → 2 |

¹ Number of problems with at least one repeat generation. Wall time spans retrieval through the final response, excluding model startup and HTTP transport to the FastAPI frontend. p95 uses the nearest rank. Decode rate divides the total predicted tokens by total decoding time across calls, including retries. Each version generated 135.2 tokens per problem on average, rounded to one decimal.

| Automatic check | v4 | v5 |
| --- | ---: | ---: |
| First generation met the three-field schema | 159/160 | 160/160 |
| Final response met the schema | 160/160 | 160/160 |
| Matched expected language heuristic | 160/160 | 160/160 |
| Matched expected verdict heuristic | 160/160 | 160/160 |
| Flagged answer disclosures | 0 | 0 |
| Full fallback matches | 0 | 0 |
| Exact reference match on check.csv | 96/100 | 87/100 |

First-generation validation checks field names, nonempty strings and two to four hints. The service can repair individual fields even if the answer does not fully match the fallback. The language heuristic looks for Kazakh-specific characters. The verdict heuristic checks the start of the diagnosis. The disclosure detector can miss equivalent forms of an answer. None of these checks can establish subject accuracy.

## What changed in the answers

On 11 of the 13 non-exact v5 answers in check.csv, the model prefixed the reference diagnosis with a calculation and kept the original hints and question. A lower verbatim match rate therefore has several possible interpretations.

For 16 of the 60 outside-pool problems, the analyzer proposed an expression marked reliable by its own rules. The diagnosis repeated that expression verbatim in **1/16** v4 responses and **15/16** v5 responses. This measures use of the supplied expression. A student might have used a different method, and even an exact arithmetic match can lead to the wrong explanation.

| Example | Observed behavior |
| --- | --- |
| [Mass · v13](https://bigmac0056.github.io/ai-hackathon-macwin/#benchmarks/v13) | v5 correctly identifies multiplication by g and recommends division. |
| [Perimeter · u03](https://bigmac0056.github.io/ai-hackathon-macwin/#benchmarks/u03) | v5 recognizes the product of the sides but adds an incorrect claim about diagonals. |
| [Impulse · u11](https://bigmac0056.github.io/ai-hackathon-macwin/#benchmarks/u11) | v5 reproduces the student's division and then gives an incorrect formula. |
| [Collision · 94](https://bigmac0056.github.io/ai-hackathon-macwin/#benchmarks/94) | A loose tolerance makes the model equate 2.68 with 2 × 8 / 6, which rounds to 2.67. |

**Limits.** This is a single sequential measurement per version. Thermal conditions, order and background load can change timing. Training and quantization changed together. These data cannot isolate their individual effects. A future assessment should use freshly held-out tasks and blind grading by bilingual subject experts.

## Dataset audit

| File | Rows | Role |
| --- | ---: | --- |
| [train.csv](../data/train.csv) | 2,000 | Organizer data |
| [synthetic.csv](../data/synthetic.csv) | 1,296 | Additional generated tasks |
| [knowledge_base.csv](../data/knowledge_base.csv) | 3,008 | Retrieval in v4, training and retrieval in v5 |
| [check.csv](../data/check.csv) | 100 | All 100 retrieved a worked example. No exact input overlap |
| [eval_unseen](../data/eval_unseen.csv) + [eval_unseen2](../data/eval_unseen2.csv) | 60 | One retrieval hit and no exact input overlap. Used during development |
| [holdout_new_topics.csv](../data/holdout_new_topics.csv) | 64 | Excluded. All 64 problem texts were present in the v5 pool |

The v5 input pool spans 289 topics, with 3,145 Russian and 3,159 Kazakh records. Counts describe the repository data before tokenization. The notebook samples retrieved demonstrations with a probability of 0.4. Training and inference retrieval defaults differ. The comparison fixes inference settings for both versions.

## Earlier experiments

The [hackathon run](../BENCH_REPORT.md) used a different system and test configuration. Its 1.78 s mean and 2.41 s p95 on 100 tasks belong to that historical report. The [team retrospective](../archive/ИТОГИ.md) records 20.6% on the jury's quality measure, with 29.4% in Russian and 11.7% in Kazakh. There is no equivalent jury score for v5.

The [archived token embedding experiment](../archive/results/quant/) used the earlier weights on check.csv. Lower bit widths were slower in that setup.

| Embeddings | Mean s | p95 s |
| --- | ---: | ---: |
| Original | 1.716 | 2.346 |
| Q4_0 | 1.609 | 2.152 |
| Q3_K | 2.037 | 2.824 |
| Q2_K | 2.275 | 3.167 |

[Earlier evaluation logs](../archive/results/eval_v2/) · [Manual rubric notes](../archive/results/eval_scores.md) · [Historical reports](../archive/results/reports/)

## Repeat the comparison

After installing dependencies and llama.cpp as described in the [README](../README.md#run-locally), run the following from the repository root. Output files are created exclusively. Use a fresh directory for another run.

```bash
make model
mkdir -p reports
curl -fL https://github.com/bigmac0056/ai-hackathon-macwin/releases/download/v1.0/model.gguf -o reports/v4.gguf
python -m bench.compare v5 models/model.gguf reports/v5.jsonl
python -m bench.compare v4 reports/v4.gguf reports/v4.jsonl
make test
```

The runner verifies each GGUF hash before launching a private server. Append `--limit 1` for a smoke test with one record per dataset. The [test suite](../tests/test_release.py) recomputes summary statistics from the published run. New runs stay separate from the checked-in evidence.

| Release | SHA-256 |
| --- | --- |
| [v4 · v1.0](https://github.com/bigmac0056/ai-hackathon-macwin/releases/tag/v1.0) | `f36e0ee5e41af50ab71121e3e3f64743dbe3b9cddcf6cf15f4bd79734d9cef96` |
| [v5 · v5.0](https://github.com/bigmac0056/ai-hackathon-macwin/releases/tag/v5.0) | `ad9f76d255d91d318c7138282e0260ff25cd9497702b88ba5d7e2f1c56598c4e` |
