# CUAD clause finding: 840 test cells, three Claude models, three arms

Maintainer-reported results of an agent clause-finding benchmark on 840 cells of the CUAD v1 test split. Sessions ran on 2026-12-02 to 2026-12-05 (UTC) against Cortrix server commit [`62e6fd3`](https://github.com/cortrix/cortrix/commit/62e6fd3d04c87f8ece320f74832cf5df59a896bd) with Claude Code 2.1.332.

This bundle is immutable. Method: [`benchmarks/cuad-clause-finding/docs/methodology.md`](../../../benchmarks/cuad-clause-finding/docs/methodology.md). How to read the numbers: [`result-interpretation.md`](../../../benchmarks/cuad-clause-finding/docs/result-interpretation.md). How to check them: [`reproduction.md`](reproduction.md).

## The task

One cell is one contract and one of CUAD's 41 clause categories. The agent finds every passage of that clause and returns each as a verbatim span with a confidence level from 1 to 5, or returns nothing when the contract has none. The official CUAD `evaluate.py` scores the spans against CUAD's expert labels. Of the 840 cells, 244 have at least one labeled passage (533 labeled passages in total) and 596 have none.

Three arms were run for each of three models, one session per cell:

- **Cortrix, tuned** (`tuned`): the agent reads the contract only through four read-only `cortrix-mcp` tools. The first call is fixed: the category name as the query, `granularity="chunk"`, `top_k=16`, reranking off, up to five parent sections of at most 32 KiB.
- **Native tools** (`native`): the agent gets the contract as one text file and may use only Read, Grep and Glob.
- **Cortrix, default** (`default`): the same Cortrix tools, with a first call that sends the full CUAD question with `granularity="chunk"` and `top_k=16`, other parameters at their `cortrix-mcp` defaults (reranking on).

The models are `claude-sonnet-5-5`, `claude-haiku-5-5` and `claude-opus-5-5` at effort `high`. All 7,560 sessions (840 cells, 3 arms, 3 models) were valid under the isolation checks in the methodology.

## Results

True positives (TP), false positives (FP) and false negatives (FN) are official counts at the 0.5 probability threshold. AUPR is the area under the precision-recall curve printed by the official script. Seconds are the median wall-clock time of a session; the arms ran on different days (arm and run day are confounded), so compare them in magnitude only.

| Model | Arm | TP | FP | FN | Precision | Recall | AUPR | Median seconds |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| Sonnet 5.5 | Cortrix, tuned | 425 | 506 | 108 | 0.456 | 0.797 | 0.567 | 10.4 |
| Sonnet 5.5 | Native tools | 429 | 568 | 104 | 0.430 | 0.805 | 0.565 | 8.0 |
| Sonnet 5.5 | Cortrix, default | 423 | 570 | 110 | 0.426 | 0.794 | 0.596 | 48.9 |
| Haiku 5.5 | Cortrix, tuned | 374 | 789 | 159 | 0.322 | 0.702 | 0.418 | 10.3 |
| Haiku 5.5 | Native tools | 380 | 1103 | 153 | 0.256 | 0.713 | 0.383 | 10.7 |
| Haiku 5.5 | Cortrix, default | 352 | 880 | 181 | 0.286 | 0.660 | 0.386 | 43.8 |
| Opus 5.5 | Cortrix, tuned | 413 | 465 | 120 | 0.470 | 0.775 | 0.554 | 10.7 |
| Opus 5.5 | Native tools | 387 | 480 | 146 | 0.446 | 0.726 | 0.523 | 10.0 |
| Opus 5.5 | Cortrix, default | 402 | 501 | 131 | 0.445 | 0.754 | 0.575 | 40.1 |

### AUPR differences (primary comparison)

Percentage points of AUPR, point estimate and 95% interval of a paired bootstrap over cells (2,000 draws, seed 20261205).

| Model | tuned - native | tuned - default | default - native |
|---|---|---|---|
| Sonnet 5.5 | +0.2 [-4.6, +4.4] | -2.9 [-8.0, +2.5] | +3.1 [-2.6, +7.2] |
| Haiku 5.5 | +3.5 [-2.0, +8.3] | +3.2 [-1.8, +9.0] | +0.3 [-5.5, +4.9] |
| Opus 5.5 | +3.1 [-2.3, +9.3] | -2.1 [-5.3, +2.7] | +5.2 [-1.4, +10.8] |

Every interval contains zero. On accuracy as AUPR measures it, no difference between the arms was detected at this sample size. The default arm's AUPR also benefits from how the benchmark orders passages inside a confidence level; see [Limitations](#limitations).

### False alarms (post hoc)

False positives per cell at the 0.5 threshold, tuned or default Cortrix arm against the native arm on the same cells. Two-sided sign test over the cells where the counts differ, and a bootstrap 95% interval of the difference in total false positives (2,000 draws, seed 20261207). This comparison was chosen after the AUPR results were known.

| Model | Native FP | Tuned FP | Change | Cells fewer / more | Sign test p | Bootstrap 95% of FP difference | Default FP | Change | Cells fewer / more | Sign test p | Bootstrap 95% |
|---|---:|---:|---:|---|---:|---|---:|---:|---|---:|---|
| Sonnet 5.5 | 568 | 506 | -10.9% | 75 / 41 | 0.002 | [-92, -31] | 570 | +0.4% | 58 / 68 | 0.42 | [-29, +33] |
| Haiku 5.5 | 1103 | 789 | -28.5% | 209 / 75 | 8.5e-16 | [-381, -248] | 880 | -20.2% | 191 / 101 | 1.5e-07 | [-294, -153] |
| Opus 5.5 | 480 | 465 | -3.1% | 80 / 59 | 0.089 | [-50, +19] | 501 | +4.4% | 65 / 72 | 0.61 | [-13, +56] |

With the tuned first call, Sonnet and Haiku report fewer non-labeled passages than with native tools; for Opus the reduction is small and its interval includes zero. With the default first call, no difference from native tools was detected for Sonnet and Opus; Haiku still shows a reduction in false alarms, but it also found fewer labeled passages: TP 352 against 380, more labeled passages in 18 cells and fewer in 38 (sign test p = 0.010, post hoc). For the tuned arm no reliable change in recall was detected: it found more labeled passages in 9, 23 and 18 cells and fewer in 16, 37 and 13 cells (Sonnet, Haiku, Opus; sign test p = 0.23, 0.09, 0.47). For the default arm the same counts are 7, 18 and 14 cells more and 16, 38 and 13 cells fewer (p = 0.093, 0.010, 1.0).

### Cross-model spread (post hoc)

Does the outcome depend less on the model when the agent reads through Cortrix? Tuned arm against native tools, across the three models:

- **False alarms.** The gap in total false positives between the most and the least false-alarming model is 324 with the tuned arm (465 to 789) and 623 with native tools (480 to 1,103). Bootstrap 95% interval of the narrowing: 222 to 379. Per cell, the spread of false positives across the three models is smaller with the tuned arm in 182 cells and larger in 94 (sign test p = 1.3e-7).
- **Finding labeled passages.** No narrowing: mean recall spread across models on the 244 cells with a label is 0.173 (tuned) and 0.177 (native); smaller in 36 cells, larger in 35 (p = 1.0). The models agree on "something found" versus "nothing found" in 717 cells (tuned) and 707 cells (native). The finding rate still depends on the model.
- **Same material.** In the tuned arm the first Cortrix result was identical for all three models in 840 of 840 cells. With native tools, the whole contract file was read in 680 (Sonnet), 629 (Haiku) and 381 (Opus) of 840 sessions.

### Tokens, time and cost

Tokens are the tokens a session sent to the model: new input plus cache reads plus cache writes, output excluded. Median per session, by contract length in characters (cells per bucket: 314, 281, 130, 83, 32). Values are rounded to whole tokens.

| Model | Arm | 0-20k | 20-50k | 50-100k | 100-200k | 200k+ |
|---|---|---:|---:|---:|---:|---:|
| Sonnet 5.5 | Cortrix, tuned | 21,662 | 38,343 | 46,910 | 48,349 | 64,330 |
| Sonnet 5.5 | Native tools | 16,408 | 23,128 | 37,638 | 76,409 | 67,163 |
| Sonnet 5.5 | Cortrix, default | 28,738 | 32,785 | 46,402 | 44,561 | 57,180 |
| Haiku 5.5 | Cortrix, tuned | 34,270 | 38,772 | 42,024 | 43,631 | 47,928 |
| Haiku 5.5 | Native tools | 19,118 | 25,188 | 40,692 | 80,806 | 94,306 |
| Haiku 5.5 | Cortrix, default | 32,245 | 33,747 | 34,134 | 34,033 | 35,958 |
| Opus 5.5 | Cortrix, tuned | 17,668 | 35,859 | 41,287 | 42,687 | 44,129 |
| Opus 5.5 | Native tools | 18,628 | 24,958 | 34,709 | 41,547 | 45,754 |
| Opus 5.5 | Cortrix, default | 17,066 | 30,584 | 32,068 | 32,281 | 46,314 |

On the 115 cells whose contract has 100,000 characters or more, the tuned arm's median session used 27.4% fewer tokens than native for Sonnet (52,736 against 72,638) and 45.2% fewer for Haiku (44,439 against 81,058); for Opus the medians are equal within 0.3% (42,818 against 42,960). Summed over those cells the saving is 9.9% for Sonnet, 40.1% for Haiku and -4.2% (more tokens) for Opus. Across all 840 cells the tuned arm used more tokens than native for every model: the median session used 36,296.5 against 22,384 (Sonnet), 37,982 against 26,099 (Haiku) and 34,589.5 against 24,024 (Opus). For Sonnet and Haiku the Cortrix arms' token use grows more slowly with contract length than native token use; for Opus the three arms are close above 100,000 characters.

Median session time with the tuned first call was 10.3 to 10.7 seconds, against 8.0 to 10.7 seconds for native tools and 40.1 to 48.9 seconds with the default first call. The median time of one `cortrix_query` call was 210, 179.5 and 178 milliseconds with the tuned first call (reranking off) and 14.6, 15.2 and 12.7 seconds with the default first call (reranking on, on a CPU-only server).

The client reports a list-price-equivalent cost per session. Summed over 840 sessions: Sonnet 62.81 (tuned), 49.99 (native), 55.00 (default); Haiku 3.12, 2.93, 2.51; Opus 104.18, 60.03, 79.51 US dollars. These are equivalents computed by the client, not money spent; sessions used a subscription login. The tuned arm had the highest equivalent cost for all three models. Its median session wrote more cache tokens than a native or a default session (13,364, 13,654 and 12,675.5 against 9,400.5, 8,923.5 and 5,289.5 for native).

## What this shows

- With a fixed, tuned first call, no AUPR difference was detected between an agent that reads through Cortrix and an agent that reads the whole contract file, on this sample, for these three models.
- For Sonnet and Haiku the tuned arm reports fewer non-labeled passages, and the three models differ less from each other in false alarms.
- The tuned first call brings the session time of the default Cortrix configuration from about 40 to 49 seconds down to about 10 seconds on the measuring hardware, at the AUPR shown above. Reranking is the main difference: on the 820 training cells, the same first call with reranking on had a median session time of 30.4 to 38.2 seconds against 11.7 to 12.2 seconds with reranking off (maintainer-reported, training data not published).
- On contracts of 100,000 characters or more, the tuned arm used fewer tokens than native tools for Sonnet and Haiku.

## What this does not show

- That Cortrix finds more labeled passages. For the tuned arm no recall difference from native tools was detected, and recall depends on the model. For the default arm, Haiku found fewer labeled passages than with native tools (TP 352 against 380; sign test p = 0.010, post hoc).
- That the false-alarm reduction holds for the default first call (not detected for Sonnet and Opus; for Haiku it came with fewer labeled passages found), or for Opus with the tuned first call.
- That any arm is more accurate than another by AUPR: every interval contains zero, and not detecting a difference is not proof that the arms are equal.
- Anything about other agents, other models, other contract collections or other clause definitions.
- That the tuned configuration is cheaper: across all cells it used more tokens than native for every model.

## Limitations

- One run per cell and arm. Variation of a session when repeated was not estimated.
- 840 of the 4,182 questions of the CUAD test split; the sample rule is in the methodology.
- The arms ran on different days (native on 2026-12-02, default 2026-12-02 and 2026-12-03, tuned 2026-12-04 and 2026-12-05, UTC). Arm and run day are confounded: pairing by cell removes differences between cells, not changes between days in the model service or the client, and the bundle has no same-day control. This applies to accuracy and to wall-clock times; times are comparable in magnitude only.
- The reranker ran on a 32-core, CPU-only server. The 12 to 15 seconds per query with reranking on is specific to that machine.
- The false-alarm and cross-model comparisons, the token statistics and the tier-only AUPR below are post hoc. The primary metric, AUPR, and the rule that chose the tuned configuration were fixed in the study plan before the test results were read; there is no public registry entry, so this is a maintainer statement.
- The AUPR orders passages inside a confidence level by the passage's retrieval score where one exists. The native arm has none. With every prediction reduced to its confidence tier (`tools/tier_only_aupr.py`), AUPR is: Sonnet tuned 0.553, native 0.548, default 0.536; Haiku 0.415, 0.373, 0.351; Opus 0.556, 0.515, 0.534. The default arm gains 3.5 to 6.0 points from the within-tier order, the tuned arm -0.2 to 1.4 and native 0.8 to 1.7, so the default arm's higher AUPR for Sonnet and Opus above is not a clean comparison.
- For three Haiku sessions the first tuned call carried two extra arguments set to their default values (`compact`, `include_parent`), and for one Haiku default session the query text differed in whitespace from the fixed text. The first-call check records this and does not invalidate a session. Later queries kept the configured `rerank`, `parent_expand_top_k` and `parent_max_bytes` in 1,226 of 1,227 Sonnet, 799 of 800 Haiku and 769 of 769 Opus later calls (counted from the session logs, which are not published).
- The measured `cortrix-mcp` build is commit [`8bdc877`](https://github.com/cortrix/cortrix/commit/8bdc877dd3f26b59178193c9721c6659f46636f6), which is not on any branch of the public repository. Over `cortrix-mcp/src` the maintainers found it identical to the pinned public commit [`8cf7e8b`](https://github.com/cortrix/cortrix/commit/8cf7e8b97cda14b8f87aa8169e74fb78122414e7); see `manifest.json`.
- The prediction files contain short excerpts of CUAD contracts (CC BY 4.0, The Atticus Project); see Attribution.

## Files

| File | Content |
|---|---|
| `manifest.json` | Upstream identities, software, arms, run dates, limitations |
| `analysis.json` | Every number above, produced by `benchmarks/cuad-clause-finding/runner/analyze.py` |
| `official-evaluate-output.json` | The line the unmodified official script printed for each arm and model |
| `per-cell/<arm>-<model>.json` | Official TP/FP/FN of each cell at 0.5, and the pooled counts at each of the 101 official thresholds |
| `sessions/<arm>-<model>.csv` | Tokens, seconds, queries and cost of each session |
| `predictions/<arm>-<model>.json` | The spans each session returned after post-processing, with their probabilities, in the official n-best format (about 0.5 MB each) |
| `reproduction.md` | How to verify and recompute |
| `checksums.sha256` | SHA-256 of every file in the bundle |

## Attribution

Contract text in the prediction files comes from CUAD v1 by The Atticus Project, licensed under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/): Hendrycks, Burns, Chen and Ball, "CUAD: An Expert-Annotated NLP Dataset for Legal Contract Review", 2021 ([arXiv:2103.06268](https://arxiv.org/abs/2103.06268)); data at [github.com/TheAtticusProject/cuad](https://github.com/TheAtticusProject/cuad). The labels are not redistributed. The official `evaluate.py` is not redistributed.
