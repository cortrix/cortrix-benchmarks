# Verifying and recomputing this bundle

Three levels, from cheapest to most independent. Commands run from the repository root. Levels 1 and 2 need only this repository and Python 3.10 or later (level 2 needs `numpy`). Level 3 also needs the CUAD data and the official `evaluate.py`, both from the upstream repository. No level runs a model session.

Level 1 and level 2 check that the published files are consistent and that the published numbers follow from them. Level 3 checks that the published predictions score as claimed under the unmodified official script. None of them checks that a fresh agent run would produce the same spans; see [Rerun a few cells](../../../benchmarks/cuad-clause-finding/README.md#rerun-a-few-cells).

## 1. Files and checksums

```bash
cd results/published/cuad-test840-claude-2026-12-v1
sha256sum -c checksums.sha256        # on macOS: shasum -a 256 -c checksums.sha256
cd ../../..
python3 benchmarks/cuad-clause-finding/tools/validate_bundle.py \
  results/published/cuad-test840-claude-2026-12-v1 --skip-analysis
```

The validator checks that every file is listed with its digest, that the manifest names the pinned upstream identities, and that each per-cell, session and prediction file covers exactly the 840 cells of `benchmarks/cuad-clause-finding/cells/test840.json`.

## 2. Every number in the README from the per-cell data

```bash
python3 -m pip install -r benchmarks/cuad-clause-finding/requirements.txt
python3 benchmarks/cuad-clause-finding/runner/analyze.py \
  --bundle results/published/cuad-test840-claude-2026-12-v1 --check
python3 benchmarks/cuad-clause-finding/tools/validate_bundle.py \
  results/published/cuad-test840-claude-2026-12-v1
```

`analyze.py` reads `per-cell/` and `sessions/` only. It recomputes the arm summaries, the AUPR from the pooled counts at the 101 official thresholds, the paired bootstrap, the false-alarm comparison, the cross-model spread and the token, time and cost statistics, and requires the result to equal `analysis.json` exactly. The AUPR bootstrap draws come from `numpy.random.default_rng` and the false-alarm and cross-model bootstrap draws from `random.Random`, with the seeds in `manifest.json`; a different generator implementation would change the draws, not the method. The validator also requires that the AUPR and precision-at-recall recomputed from the per-cell curves equal the lines recorded in `official-evaluate-output.json`.

## 3. The predictions under the official script

```bash
python3 benchmarks/cuad-clause-finding/runner/prepare_data.py --urls     # where the pinned upstream files are
# download data.zip, evaluate.py and category_descriptions.csv from that commit, then:
python3 benchmarks/cuad-clause-finding/runner/prepare_data.py --zip <path>/data.zip --out-dir <data dir>

python3 benchmarks/cuad-clause-finding/runner/score.py predictions \
  --test-json <data dir>/test.json \
  --evaluate-py <path>/evaluate.py --category-descriptions <path>/category_descriptions.csv \
  --python <python with numpy, pandas and scikit-learn> \
  --predictions results/published/cuad-test840-claude-2026-12-v1/predictions/tuned-sonnet.json \
  --per-cell results/published/cuad-test840-claude-2026-12-v1/per-cell/tuned-sonnet.json \
  --out <work dir>/score-tuned-sonnet
```

The scorer checks the SHA-256 of `evaluate.py` and `category_descriptions.csv`, copies them unchanged into a scratch folder, runs `python evaluate.py`, and compares the official numbers with the reimplementation in `cuad_metrics.py`: per-cell counts at 0.5, pooled precision and recall, and AUPR and precision at 80% and 90% recall. It exits with an error on any difference. With `--per-cell` it also requires that the pooled counts at all 101 thresholds, for every cell, equal the published per-cell file. Repeat for the other eight files in `predictions/`. The expected official lines are in `official-evaluate-output.json`, for example `AUPR: 0.567, Precision at 80% Recall: 0.422, Precision at 90% Recall: 0.000` for `tuned-sonnet`.

The reference run used Python 3.12.13, numpy 2.5.5, pandas 3.1.1 and scikit-learn 1.9.1.

The AUPR with every prediction reduced to its confidence tier (README, Limitations):

```bash
python3 benchmarks/cuad-clause-finding/tools/tier_only_aupr.py \
  --test-json <data dir>/test.json --bundle results/published/cuad-test840-claude-2026-12-v1
```
