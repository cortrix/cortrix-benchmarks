# Verifying and recomputing this bundle

Three levels, from cheapest to most complete. Commands run from the repository root. Levels 1 and 2 need only this repository and Python 3.10 or later; no model, service or dataset. Level 3 runs the benchmark again.

## 1. Files and checksums

```bash
cd results/published/nista-project-review-deepseek-2026-12-v1
sha256sum -c checksums.sha256        # on macOS: shasum -a 256 -c checksums.sha256
cd ../../..
```

## 2. Every number in the README from the per-answer files

```bash
python3 benchmarks/nista-project-review/tools/validate_bundle.py \
  results/published/nista-project-review-deepseek-2026-12-v1
python3 benchmarks/nista-project-review/tools/analyze.py \
  --bundle results/published/nista-project-review-deepseek-2026-12-v1 --check
```

`validate_bundle.py` checks that every file is listed with its digest, that answers, session metrics, predictions and primary judgments cover all 900 answers (150 questions, 2 arms, 3 passes), that each final grade follows from the primary, secondary and adjudicated judgments, and that `analysis.json` follows from the per-answer files. `analyze.py` recomputes the grades, model requests, tokens, cost upper bound, times, out-of-bound assertions, literal matches and judge agreement for the views `answerable`, `missing_evidence` and `all_questions`, and requires the result to equal `analysis.json` exactly.

The answer texts are in `predictions/`, the judges' grades and reasons in `judgments/`. The questions, reference answers and judging criteria the judges received are in `benchmarks/nista-project-review/questions/` and `references/`; `manifest.json` records their SHA-256.

## 3. Grade or answer again

To grade the published answers again with your own judges, or to run the whole benchmark on a clean machine (download the data, install Cortrix at the commit in `manifest.json` or any other, start the application, answer, grade, assemble and validate), follow [`benchmarks/nista-project-review/docs/reproduction.md`](../../../benchmarks/nista-project-review/docs/reproduction.md). A new run is a new measurement: the model is served by an external API and the judges are models, so expect differences between runs, in the range the three passes here show.
