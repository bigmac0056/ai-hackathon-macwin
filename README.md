# MacWin · Bilingual AI Tutor

**A local tutor that explains mistakes in Russian and Kazakh.** MacWin runs a fine-tuned Qwen3.5-0.8B on a CPU. Given a problem, a student's answer and a reference answer, it returns a diagnosis, two to four hints and a question to check understanding.

[**Try the interactive demo**](https://bigmac0056.github.io/ai-hackathon-macwin/) · [**Compare v4 and v5**](https://bigmac0056.github.io/ai-hackathon-macwin/#benchmarks/v13) · [Download v5](https://github.com/bigmac0056/ai-hackathon-macwin/releases/tag/v5.0) · [Training notebook](kaggle/train_tutor.ipynb)

[![MacWin playground showing a real Russian physics problem and the v5 diagnosis](docs/playground.png)](https://bigmac0056.github.io/ai-hackathon-macwin/)

The public demo replays **160 real problems and 320 recorded responses**. [Run locally](#run-locally) to edit a problem and generate new feedback. After installation, inference needs no internet connection or API key.

## A mistake the model can explain

A physics student needs to find mass from a weight of 490 N and gravitational acceleration of 9.8 m/s². The student enters **4,802 kg**.

| Version | Diagnosis, translated from Russian |
| --- | --- |
| v4 | “You divided weight by gravitational acceleration…” |
| **v5** | “Your answer 4802 kg is 490 × 9.8. You multiplied weight by gravitational acceleration, but mass is weight divided by gravitational acceleration.” |

The arithmetic analyzer proposes a calculation that could explain the student's number. The model then turns that calculation into feedback. [Inspect the original answers](https://bigmac0056.github.io/ai-hackathon-macwin/#benchmarks/v13) or [see a failure on impulse](https://bigmac0056.github.io/ai-hackathon-macwin/#benchmarks/u11), where v5 recognizes the calculation but gives an incorrect formula.

## Results

We ran both releases on the same **Apple M3, four CPU threads**, with the same retrieval and inference code. On this run, v5 reduced mean response time by **20.4%** and increased decoding throughput by **30.7%**.

| Measure | v4 · hackathon | v5 · current |
| --- | ---: | ---: |
| GGUF size | 478.22 MiB | **416.36 MiB** |
| Mean latency · all 160 | 2.946 s | **2.344 s** |
| p95 latency | 4.405 s | **3.507 s** |
| Decoding throughput | 63.31 tok/s | **82.72 tok/s** |
| Problems requiring a retry | 8 | **3** |
| Valid final response structure | 160/160 | 160/160 |
| Answer disclosures flagged by the project filter | 0 | 0 |

These checks measure runtime and output structure. A well-formed response can still teach an incorrect rule. Neither model has a verified teaching-accuracy score on this comparison.

[Full results and limitations](docs/RESULTS.md) · [Raw generations, timings and hashes](bench/results/v4-v5.json) · [Historical hackathon report](BENCH_REPORT.md)

## How the project evolved

| Stage | Engineering change | Evidence |
| --- | --- | --- |
| First prototype | Added synthetic exercises, JSON parsing, language checks and retry logic to the organizer's baseline. | [First notebook](https://github.com/bigmac0056/ai-hackathon-macwin/tree/97e91cf) |
| v3 | Retrieved worked examples and trained with a 70% example sampling probability. | [Retrieval implementation](https://github.com/bigmac0056/ai-hackathon-macwin/commit/5076070) |
| v4 | Expanded coverage, matched the final question as well as the problem, and used rank-16 LoRA. | [Hackathon release v1.0](https://github.com/bigmac0056/ai-hackathon-macwin/releases/tag/v1.0) |
| v5 | Added arithmetic analysis, expanded the training pool to 6,304 records, raised LoRA rank to 32 and quantized token embeddings to Q4_0. | [Notebook](kaggle/train_tutor.ipynb) · [Weights](https://github.com/bigmac0056/ai-hackathon-macwin/releases/tag/v5.0) |

The project started at AI for Education 2026. The team placed 18th of 46. Feedback from the judges highlighted generic explanations on unfamiliar tasks. That led to two changes after the event. We started testing on problems outside the retrieval pool and added a numerical check of how the student might have reached their answer. [Team retrospective in Russian](archive/ИТОГИ.md)

## How it works

```mermaid
flowchart LR
    A[Problem and answers] --> B[Arithmetic analysis]
    A --> C[Example retrieval]
    B --> D[Prompt]
    C --> D
    D --> E[Qwen3.5 via llama.cpp]
    E --> F[Format and language checks]
    F --> G[Diagnosis, hints and follow-up]
```

- **Retrieval.** An inverted character n-gram index searches 6,304 problems across 289 topics in math, physics, chemistry and computer science. The [retriever](app/tutor.py) checks language, answer correctness, mathematical symbols and question similarity.
- **Training.** The [Kaggle notebook](kaggle/train_tutor.ipynb) trains LoRA for two epochs, with rank 32, alpha 64 and an effective batch of 16. It applies loss to the tutor response and samples retrieved examples with probability 0.4.
- **Inference.** [FastAPI](app/server.py) calls llama.cpp with a JSON schema. The service checks the response, may retry and can fall back to a template. Numerical matches are hypotheses. Teachers should review the hints before using them in class.

## Run locally

Requires Python 3.10+, Bash, curl, Make and a recent CPU build of llama.cpp with `llama-server` on your PATH. The benchmark used build b12977.

```bash
git clone https://github.com/bigmac0056/ai-hackathon-macwin.git
cd ai-hackathon-macwin
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
make serve
```

Open [the playground](http://127.0.0.1:8000/demo) or [the API docs](http://127.0.0.1:8000/docs). The first start downloads and verifies the v5 GGUF. A different file at `models/model.gguf` stops installation to protect existing weights. Move it aside before installing v5.

**macOS shortcut** · Install llama.cpp with `brew install llama.cpp`, then double-click [MacWin.command](MacWin.command). It prepares the Python environment and opens port 18005. Press Ctrl+C in Terminal to stop the service.

**Docker on x86-64** · Run `make docker-build` and `make docker-run`. The container uses the organizer's base image and the verified v5 GGUF. The default limits are four CPU cores and 8 GiB RAM.

### API example

```bash
curl -s http://127.0.0.1:8000/tutor \
  -H 'Content-Type: application/json' \
  -d '{"subject":"physics","language":"ru","task":"Вес тела на Земле 490 Н. Найдите массу тела, g = 9,8 м/с².","correct_answer":"50 кг","student_answer":"4802 кг"}'
```

The response contains `diagnosis`, `hint_steps` and `check_question`. Use `ru` or `kk` with `math`, `physics`, `chemistry` or `informatics`. The UI shows the response source and labels recorded examples separately.

## Reproduce and inspect

| Command or folder | Purpose |
| --- | --- |
| `make test` | Check the published metrics, dataset overlap, demo records and basic response behavior without downloading weights |
| `make bench` | Run 100 questions against the local service on port 8000 and write reports under `reports/` |
| [Evaluation guide](docs/RESULTS.md) | Repeat the paired v4/v5 runs and inspect limitations |
| [data/](data/) | Source datasets and synthetic problem generators |
| [archive/](archive/) | Hackathon drafts, historical runs, teacher edits and quantization experiments |

## Credits and licenses

Team MacWin built this project on the [AI for Education starter](docs/TZ.md). Байсақ Нұржан reviewed Kazakh training examples. [AI tooling and provenance](AI_TOOLS.md) · [MIT code license](LICENSE) · [Qwen3.5-0.8B](https://huggingface.co/Qwen/Qwen3.5-0.8B) and [Apache 2.0 model license](models/LICENSE-Qwen.txt) · [Inter Tight font license](app/static/fonts/OFL-LICENSE.txt).
