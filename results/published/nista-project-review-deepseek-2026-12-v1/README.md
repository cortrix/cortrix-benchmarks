# NISTA project review: 150 questions, DeepSeek Flash, two arms, three passes

Maintainer-reported results of the [NISTA project review benchmark](../../../benchmarks/nista-project-review/README.md). All 900 answers (150 questions, 2 arms, 3 passes) were produced on 2026-12-15 between 11:54 and 15:38 UTC against Cortrix server commit [`1540fbc`](https://github.com/cortrix/cortrix/commit/1540fbc2293c17de324d32f38ec19ccf186f2590), the head of `main` on that day, installed from the public Docker quick start. Every answer was graded by model judges on the same day; no human graded any answer.

This bundle is immutable. Method: [`methodology.md`](../../../benchmarks/nista-project-review/docs/methodology.md). How to read the numbers: [`result-interpretation.md`](../../../benchmarks/nista-project-review/docs/result-interpretation.md). How to check them: [`reproduction.md`](reproduction.md).

## The task

The data is the official public NISTA Major Projects data: two annual files (2024-25 and 2025-26), 402 project-year rows, 21 columns, published under the Open Government Licence v3.0. The 150 questions, their reference answers and the judging criteria were written by the benchmark maintainers. A question names specific projects and reporting years and asks what a field says, which rating authority said what, what a narrative discloses, how two years differ, or something the files do not disclose. An answer is correct only when every value, date, rating, blank and exemption is attributed to the right project, year and rating authority and nothing unsupported is asserted.

Two arms, with the same model and harness:

- **Cortrix application** (`cortrix`): the agent calls four read-only tools over the two files as stored and retrieved in Cortrix, inside the web application in `benchmarks/nista-project-review/app/`.
- **Native file tools** (`native`): the agent reads the two CSV files directly in a fresh container with shell and file tools, without network access.

Model: `deepseek-flash` as served by the DeepSeek API on 2026-12-15, reasoning effort low, maximum output 8,192 tokens, one request at a time, no automatic retries. Harness: DeepSeek Harness 0.2.1rc2. Judges: GPT-6.1 Sol at high effort through Codex CLI 0.167.1, with network access and web search disabled.

## Results

The questions fall into two groups that are defined in the methodology for every run. `answerable` (132 questions) is the headline: the files contain the answer, or the question tests a boundary the answer must respect. `missing_evidence` (18 questions) asks about something the files cannot answer, such as a reporting year that is not covered; the correct answer says so.

### Answerable questions (132)

| Arm | Pass | Correct | Partial | Incorrect |
|---|---:|---:|---:|---:|
| Cortrix application | 1 | 129 | 1 | 2 |
| Cortrix application | 2 | 131 | 0 | 1 |
| Cortrix application | 3 | 131 | 1 | 0 |
| Native file tools | 1 | 118 | 2 | 12 |
| Native file tools | 2 | 115 | 4 | 13 |
| Native file tools | 3 | 112 | 5 | 15 |

Correct answers per pass: Cortrix application 130.3 on average (129 to 131, 98.7 percent), native file tools 115.0 (112 to 118, 87.1 percent). The three passes repeat the same questions, so the range shows run-to-run variation of one setup, not independent samples.

Correct answers by question family, passes 1, 2 and 3:

| Family | Questions | Cortrix application | Native file tools |
|---|---:|---|---|
| core_review | 22 | 21, 22, 22 | 16, 14, 13 |
| table_lookup | 19 | 19, 19, 19 | 19, 19, 19 |
| rating_authority | 19 | 19, 19, 19 | 19, 19, 19 |
| narrative_evidence | 18 | 16, 17, 18 | 17, 16, 15 |
| cross_year_table | 18 | 18, 18, 18 | 15, 16, 17 |
| cross_year_narrative | 18 | 18, 18, 17 | 15, 14, 12 |
| multi_project | 18 | 18, 18, 18 | 17, 17, 17 |

On single-field lookups and ratings both arms answered every question correctly in every pass. The difference comes from the mixed `core_review` set and from questions that combine both years.

The judges confirmed no out-of-bound assertion (an invented failure probability, violation finding, owner or deadline, an authoritative date without a source, or amounts on different price bases subtracted directly) in any Cortrix application answer, and 19, 12 and 16 in the native answers of passes 1, 2 and 3.

### Missing-evidence questions (18)

| Arm | Pass | Correct | Partial | Incorrect |
|---|---:|---:|---:|---:|
| Cortrix application | 1 | 7 | 6 | 5 |
| Cortrix application | 2 | 8 | 7 | 3 |
| Cortrix application | 3 | 7 | 6 | 5 |
| Native file tools | 1 | 17 | 1 | 0 |
| Native file tools | 2 | 18 | 0 | 0 |
| Native file tools | 3 | 18 | 0 | 0 |

Correct answers per pass: Cortrix application 7.3 on average (7 to 8), native file tools 17.7 (17 to 18). In this group native file tools did better. The judges' reasons show the pattern: the Cortrix application answers reproduced the available records of the project accurately and did not invent the missing content, but in most of the partial and incorrect answers they did not state the conclusion the question asks for, for example that neither file covers 2026-27 and therefore no 2026-27 rating can be given, or that a withheld amount cannot be treated as zero. No answer of either arm in this group had a confirmed out-of-bound assertion.

### Tokens, time and cost

Per pass over the 132 answerable questions, averaged over the three passes:

| Arm | Model requests | Input tokens | Output tokens | Cost upper bound (CNY) | P50 seconds | P95 seconds |
|---|---:|---:|---:|---:|---:|---:|
| Cortrix application | 396 | 2,459,476 | 241,352 | 6.85 | 12.3 to 14.9 | 23.5 to 29.4 |
| Native file tools | 588 | 4,346,991 | 165,085 | 10.01 | 13.0 to 14.4 | 22.3 to 25.5 |

The Cortrix application makes exactly three model requests per question; a native answer took 4.5 on average. A Cortrix application answer used about 18,600 input tokens, a native answer about 32,900. Time per question is similar in magnitude; the two arms are timed differently (inside a running service and from container start), so compare times in magnitude only. Cost is an upper bound at list price for the answering calls only (2 CNY per million input tokens with cache hits at full price, 8 CNY per million output tokens); it is not a bill, and indexing, embedding, reranking, hosting and judging are not in it. All 900 answers together came to 57.00 CNY on that upper bound.

### Judge agreement

A second judge re-graded a seeded random sample of 180 answers (20 percent). It gave the same grade as the primary judge on 176 of them (97.8 percent, Cohen's kappa 0.85); on the 168 sampled answerable answers, 164 (97.6 percent, kappa 0.81). Nine answers with a material difference (a different grade, different missing points or different unsupported claims) went to a third judge, whose grade is final for them.

## What this shows

- On 132 questions about two years of official project data, the Cortrix application answered 129 to 131 correctly per pass and native file tools 112 to 118, with the same model, harness and questions.
- The Cortrix application answers had no confirmed out-of-bound assertions; native answers had 12 to 19 per pass.
- The Cortrix application used about 43 percent fewer input tokens per answerable question and fewer model requests, at a similar time per question.

## What this does not show

- That the Cortrix application handles questions the files cannot answer as well as native file tools: on the 18 missing-evidence questions it was correct 7 or 8 times per pass against 17 or 18.
- That the difference comes from Cortrix storage and retrieval alone. The arms differ in fact store, retrieval, prompts, structured output, validation, container resources and timing; the difference belongs to the whole Cortrix application against native file tools.
- Anything about other models, other data, other languages or other question types.
- A statistical significance: three passes of the same questions show run-to-run variation, not a confidence interval.

## Limitations

- Only model judges grade, all from one model family and setting; a shared bias of that model is not averaged out by the second judge or the adjudicator. The Cortrix application's displayed answer includes quoted source text, which the rubric lets count toward coverage.
- One dataset of one publisher, 402 rows, English narratives. The Cortrix application writes its review drafts mostly in Chinese (117 of 150 answers in pass 1), the native arm in English; judges grade both under the same English rubric.
- `deepseek-flash` is served by an external API whose weights and serving stack can change; a later run may differ for reasons outside the benchmark.
- The native arm runs in a container limited to 2 CPU and 2 GiB; the Cortrix application runs against a service on the host. The host is a 32-core, CPU-only Linux server.
- The share of numbers, dates and ratings in an answer that literally occur in the source files is in `sessions/metrics.csv` (Cortrix application 100 percent, native 97.1 to 97.7 percent on answerable questions). It is a pattern match that the Cortrix application's quoted source text raises; it does not decide correctness.

## Files

| File | Content |
|---|---|
| `manifest.json` | Cortrix commit and image, application build, Harness, native container, model settings, judges, dataset and question-set checksums, spend cap |
| `analysis.json` | Every number above, by group, arm, pass and family, produced by `benchmarks/nista-project-review/tools/analyze.py` |
| `per-question/answers.csv` | One row per answer: arm, pass, question, family, group, primary, secondary and final grade |
| `sessions/metrics.csv` | One row per answer: time, model requests, tokens, cost upper bound, out-of-bound assertions, literal matches |
| `judgments/primary.json`, `secondary.json`, `adjudication.json` | Every judgment with the judge's reason, matched and missing points, unsupported claims and source references |
| `judgments/agreement.json` | Primary and secondary grade of each sampled answer |
| `predictions/<arm>-pass<k>.json` | The text of every graded answer, as recorded (Cortrix application answers are mostly in Chinese) |
| `reproduction.md` | How to verify and recompute |
| `checksums.sha256` | SHA-256 of every other file in the bundle |

## Attribution

Contains public sector information licensed under the [Open Government Licence v3.0](https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/): NISTA Major Projects annual report data 2024-25 and 2025-26, published on GOV.UK. Answers and judgments quote short passages of that data.
