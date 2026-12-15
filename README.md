# Cortrix Benchmarks

Cortrix Benchmarks provides retrieval-quality methodology, runner code, validation contracts, and curated maintainer-reported result bundles for Cortrix.

## Published result bundle

The [three-dataset full-corpus retrieval bundle](results/published/beir-three-full-corpus-2026-07-v1/README.md) records six cells across SciFact, FiQA, and NFCorpus:

- Full Stack
- Embedding + Reranking

The bundle includes exact scorecards, profile identity, source locks, validity status, limitations, a maintainer rerun procedure, and a SHA-256 inventory. It measures retrieval quality only; it does not establish end-to-end answer quality, universal domain performance, or business outcomes.

The published scores are maintainer-reported full-corpus measurements. The repository lets readers inspect and checksum the scorecards, requested profiles, method, and source identities. It does not yet provide a completed independent public rerun or independent per-query recomputation. A requested Full Stack profile included the configured embedding, reranking, and query-processing stages; the profile comparison does not isolate the causal contribution of any one feature.

## Agent clause-finding benchmark

[CUAD clause finding](benchmarks/cuad-clause-finding/README.md) measures an end-to-end task rather than retrieval alone: an agent finds every passage of one clause category in one contract and returns verbatim spans with a confidence level, scored with the official CUAD `evaluate.py`. It compares an agent that reads the contract through Cortrix with one that reads the contract file with native tools.

The [840-cell result bundle](results/published/cuad-test840-claude-2026-12-v1/README.md) records three Claude models in three arms: through Cortrix with a tuned first call, native tools, and through Cortrix with the default first call. On AUPR no difference between the arms was detected at this sample size. With the tuned first call, Sonnet and Haiku report fewer non-labeled passages than with native tools, no difference was detected for Opus, and with the default first call only Haiku shows a reduction, together with fewer labeled passages found (TP 352 against 380; sign test p = 0.010, post hoc). The bundle includes per-cell counts, per-session statistics and the predictions, so readers can recompute every number without running a model:

```bash
python3 benchmarks/cuad-clause-finding/tools/validate_bundle.py \
  results/published/cuad-test840-claude-2026-12-v1
```

The scores are maintainer-reported measurements of one run per cell on an 840-question subset of the CUAD test split. The upstream CUAD data and its official scoring script are not distributed here; the benchmark README says how to obtain and verify them.

## Agent project-review benchmark

[NISTA project review](benchmarks/nista-project-review/README.md) measures an agent answering 150 questions about two years of official UK NISTA Major Projects data (402 project-year rows). The data is official public data; the questions, reference answers and judging criteria were written by the benchmark maintainers. It compares a web application in which the agent reads the data through Cortrix with an agent that reads the CSV files with native tools, using the same DeepSeek model and harness. The whole benchmark, including the application, runs from this repository.

The [900-answer result bundle](results/published/nista-project-review-deepseek-2026-12-v1/README.md) records three passes of both arms. On the 132 questions the files can answer, the Cortrix application was correct on 129 to 131 per pass and native file tools on 112 to 118. On the 18 questions the files cannot answer, native file tools were correct on 17 or 18 per pass and the Cortrix application on 7 or 8. Grades come from model judges only. The bundle includes every answer, every judgment and per-answer metrics, so readers can recompute every number without running a model:

```bash
python3 benchmarks/nista-project-review/tools/validate_bundle.py \
  results/published/nista-project-review-deepseek-2026-12-v1
```

## Source access and historical provenance

The Core snapshot used for these measurements, [`4a6299ca86c7bec21ed7b8989a729a198fe5a42a`](https://github.com/cortrix/cortrix/tree/4a6299ca86c7bec21ed7b8989a729a198fe5a42a), is now publicly inspectable. The immutable v1 bundle's reproduction guide and [`provenance/source-equivalence.json`](provenance/source-equivalence.json) retain the source-availability wording recorded before the Core repository became public. Read that wording as historical snapshot metadata, not as the current availability state.

This availability update does not change the measurement source locks, runner or profile files, scores, or result checksums. It also does not claim that an independent public rerun has been completed.

## Inspect and verify the bundle files

```bash
python3 benchmarks/beir-retrieval-quality/tools/validate_release_candidate.py \
  results/published/beir-three-full-corpus-2026-07-v1

cd results/published/beir-three-full-corpus-2026-07-v1
shasum -a 256 -c checksums.sha256
```

These checks verify bundle structure and file identity, not an independent rerun of the measurements. For citation, pin the bundle directory to a 40-character Git commit rather than a mutable branch.

## Try the runner on a bounded sample

Start with a supported BEIR dataset obtained from its upstream distributor, then cap the run:

```bash
export CORTRIX_BENCH_WORKDIR="${CORTRIX_BENCH_WORKDIR:-/tmp/cortrix-benchmarks/beir-retrieval-quality}"

python3 benchmarks/beir-retrieval-quality/runner/run_benchmark.py run \
  --base-url http://127.0.0.1:8080 \
  --work-dir "$CORTRIX_BENCH_WORKDIR" \
  --datasets scifact \
  --profiles vector_only \
  --seed 44044 \
  --max-queries 30 \
  --max-corpus-docs 1000
```

This capped path is quick validation for installation, pipeline behavior, configuration, source-document mapping, and metric generation. Its scores are not comparable to the published full-corpus measurements and cannot support a performance claim.

Downloaded datasets, raw runs, logs, model files, and runtime databases are not distributed in this repository and must remain outside Git.

## Documentation

- [Benchmark overview](benchmarks/beir-retrieval-quality/README.md)
- [Methodology](benchmarks/beir-retrieval-quality/docs/methodology.md)
- [Local reproduction](benchmarks/beir-retrieval-quality/docs/local-reproduction.md)
- [Result interpretation](benchmarks/beir-retrieval-quality/docs/result-interpretation.md)
- [Source equivalence](provenance/README.md)
- [CUAD clause finding: overview](benchmarks/cuad-clause-finding/README.md)
- [CUAD clause finding: methodology](benchmarks/cuad-clause-finding/docs/methodology.md)
- [CUAD clause finding: result interpretation](benchmarks/cuad-clause-finding/docs/result-interpretation.md)
- [NISTA project review: overview](benchmarks/nista-project-review/README.md), with [methodology](benchmarks/nista-project-review/docs/methodology.md), [result interpretation](benchmarks/nista-project-review/docs/result-interpretation.md) and [reproduction](benchmarks/nista-project-review/docs/reproduction.md)

## Project governance

- [Contributing](CONTRIBUTING.md): contribution workflow, DCO 1.1, and benchmark challenges.
- [Maintainers](MAINTAINERS.md): ownership, acknowledgment targets, and recusal rules.
- [Security policy](SECURITY.md): private vulnerability reporting and supported versions.
- [Code of Conduct](CODE_OF_CONDUCT.md): community standards and private reporting.

## License

- Code under `benchmarks/beir-retrieval-quality/runner/`, `tests/`, and `tools/`, under `benchmarks/cuad-clause-finding/runner/`, `tests/`, and `tools/`, and under `benchmarks/nista-project-review/app/`, `runner/`, `tests/`, and `tools/` is licensed under `Apache-2.0`.
- Documentation, schemas, prompts, cell lists, curated results, and provenance are licensed under `CC-BY-4.0`.
- Third-party datasets are not included, with one exception: the CUAD result bundle contains short contract excerpts from CUAD v1 (The Atticus Project, CC BY 4.0) in its prediction files, with attribution. Their original terms continue to apply.

Historical code revisions before this license mapping changed remain available under `AGPL-3.0-only`; history is not rewritten or dual-licensed. See [LICENSES/README.md](LICENSES/README.md) for the current path mapping, current and historical license texts, and [COPYRIGHT.md](COPYRIGHT.md) for copyright information.
