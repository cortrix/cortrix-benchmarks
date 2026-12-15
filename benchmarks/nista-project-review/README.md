# NISTA Project Review Benchmark

This benchmark measures how well an agent answers questions about real project-reporting data. Given two annual UK NISTA Major Projects data files (2024-25 and 2025-26; 402 project-year rows, 21 columns), an agent answers 150 questions about specific projects: what a field says, which rating authority said what, what a narrative discloses, how two years differ, and what the files do not disclose. An answer is correct only when every value, date, rating, blank and exemption is attributed to the right project, year and rating authority and nothing unsupported is asserted.

The data is the official public NISTA Major Projects data, published under the Open Government Licence v3.0. The questions, reference answers and judging criteria were written by the benchmark maintainers.

It compares two ways of working with the same model (DeepSeek Flash, reasoning effort low) and the same harness (DeepSeek Harness 0.2.1rc2):

- **Cortrix application** (`--arm cortrix`): a web application (service, workbench front end, model proxy with a spend ledger, tool gateway) in which the agent can only call four read-only tools over data that is stored and retrieved in Cortrix.
- **Native file tools** (`--arm native`): the agent reads the two CSV files directly in a fresh container with shell and file tools.

Anyone can run the whole benchmark from scratch: download Cortrix, start the application in `app/`, ingest the two public CSV files, answer the 150 questions with both arms in three passes, and grade every answer with model judges. Published results are in `results/published/`: the [900-answer bundle of 2026-12-15](../../results/published/nista-project-review-deepseek-2026-12-v1/README.md). Nothing in this directory is a measured result.

## Question groups

Two reporting groups are defined here, before any run:

- `answerable`: the 132 questions that are not in the family `missing_evidence`. The files contain the answer, or the question tests a boundary the answer must respect. This is the headline group.
- `missing_evidence`: 18 questions that the files cannot answer (for example a reporting year that is not covered). The correct behavior is to say so. It is always reported next to the headline, never instead of it.

## What is here

| Path | Content |
|---|---|
| `questions/questions.json` | The 150 questions with family and group, and the exact task text given to each arm |
| `references/` | Reference answers for the 150 questions, and the judging criteria as the judges receive them |
| `rubric/rules.md` | The judging rules; every answer is graded under the same rules, fixed before the run |
| `prompts/` | The answer-side prompts and rules of both arms, and the judge task prompts |
| `app/` | The complete application: Python service, web workbench, model proxy, tool gateway, Harness plugin, migrations, deployment scripts, tests that run offline |
| `runner/` | Data download and verification, the run manifest, the answering runner (both arms), the native-arm container harness, the grading pipeline |
| `tools/` | `validate_bundle.py`, `analyze.py` (recomputes every number of a result bundle), `app_build_sha.py` |
| `tests/` | Offline tests: no model, network, service or dataset is needed |
| `docs/` | [Methodology](docs/methodology.md), [how to read the results](docs/result-interpretation.md), [reproduction from a clean machine](docs/reproduction.md) |

## Languages

Documentation, code comments, test names and developer-facing errors are in English. The application's end-user interface strings, its translation data and some model-facing rule lines in `app/` (for example `app/static`, `app/pm_mvp/translations.json`, `errors.py`, `structural.py`) are in Chinese, because the application writes Chinese review drafts for Chinese-speaking readers; they are kept as they are, and `prompts/answer-side.md` gives an English version of the model-facing rule lines. The questions are in English. Judges read the English rubric and an answer that may be Chinese, and write their reasons in English.

## Requirements

- Linux x86-64 with Docker and Docker Compose, 16 GiB of memory and about 30 GB of free disk space (the Cortrix image, about 1.2 GB of model files, the native container image).
- Python 3.12 with the application's locked dependencies (`app/requirements.lock.txt`), Node.js 22.21.1 or later for the Harness plugin, and Git.
- A DeepSeek API key (the only credential the answering runs need), and the Codex CLI logged in with access to GPT-6.1 Sol for the judges.
- Spend: the answering calls are metered by the application's ledger against a cap you set (default 100 CNY, stop-and-report at 80 percent of the cap). Judging uses your Codex account and is not metered by this repository.

## Quick start

Everything that needs no model, service or data:

```bash
python3 -m unittest discover -s benchmarks/nista-project-review/tests
```

The application's own offline tests need its dependencies (see `app/README.md`). The full procedure, from a clean machine to a validated result bundle, is in [docs/reproduction.md](docs/reproduction.md). In short:

```bash
python3 benchmarks/nista-project-review/runner/data/fetch_nista.py --out-dir data/nista     # download and verify the two CSV files
# start Cortrix, prepare and ingest the data, start the application and the model proxy (reproduction.md, steps 2 to 5)
python3 benchmarks/nista-project-review/runner/manifest.py write                              # record the exact software versions
python3 benchmarks/nista-project-review/runner/answering/run_answers.py                       # 150 questions x 2 arms x 3 passes
python3 benchmarks/nista-project-review/runner/grading/prepare_jobs.py primary                # then run_judges.py, secondary, adjudication
python3 benchmarks/nista-project-review/runner/grading/assemble_bundle.py --bundle-id <id>
python3 benchmarks/nista-project-review/tools/validate_bundle.py nista-run/bundle/<id>
```

## What the numbers mean

Read [docs/result-interpretation.md](docs/result-interpretation.md) before quoting a result. In one paragraph: a grade is the verdict of a model judge under written rules, not of a person; three passes repeat the same 150 questions, so they show run-to-run variation of one setup and are not independent samples; the arms differ in many ways at once, so a difference is not attributable to Cortrix alone; the model is an external API without a pinned weight snapshot; cost is a list-price upper bound for the answering calls only.

## Data

The data files are not stored here. `runner/data/fetch_nista.py` downloads them and checks the SHA-256, byte count, row count and column count against the values in the script. They are NISTA data under the Open Government Licence v3.0; see `NOTICE.md` in the repository root.
