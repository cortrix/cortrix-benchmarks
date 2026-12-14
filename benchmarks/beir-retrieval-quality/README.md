# BEIR Retrieval Quality Benchmark

This benchmark evaluates Cortrix retrieval quality against supported BEIR datasets. It provides two deliberately separate paths:

1. Full-corpus measurement for a curated, citable result bundle.
2. Deterministic capped validation for checking a local installation before committing full-corpus resources.

## Supported upstream datasets

- SciFact
- NFCorpus
- FiQA
- Quora
- Webis-Touche2020
- HotpotQA

No dataset corpus, queries, qrels, or derived fixture is distributed here. The runner obtains supported archives from the configured upstream source and stores them under `--work-dir`.

## Dataset sources

The archives are the [BEIR](https://github.com/beir-cellar/beir) packaging (Thakur et al., 2021, [arXiv:2104.08663](https://arxiv.org/abs/2104.08663)) of these datasets:

- [SciFact](https://github.com/allenai/scifact): Wadden et al., 2020, [arXiv:2004.14974](https://arxiv.org/abs/2004.14974).
- [NFCorpus](https://www.cl.uni-heidelberg.de/statnlpgroup/nfcorpus/): Boteva et al., 2016, ECIR 2016.
- [FiQA-2018](https://sites.google.com/view/fiqa/): Maia et al., 2018, WWW '18 Companion.
- Quora Question Pairs: Quora, 2017.
- Webis-Touche2020 and HotpotQA: see the BEIR paper for their sources.

Each dataset remains under its owners' terms. Published results here report dataset names and measured scores only. Anyone rerunning the benchmark obtains each dataset from its source and is responsible for following its terms.

## Profiles

- `vector_only`: sampled vector retrieval baseline.
- `full_stack`: sampled full-stack validation.
- `bge_m3_rerank_baseline_v2`: BGE-M3 embedding with `bge-reranker-v2-m3`, without LLM-dependent ingestion or query stages.
- `bge_m3_rf_pool_listwise`: Full Stack profile with the pinned LLM-dependent ingestion and query contract.

A requested profile does not prove that every runtime feature was active. Published results therefore report scientific validity and strict feature completeness separately. The profile comparison also does not isolate the contribution of an individual feature.

## Self-test

```bash
python3 benchmarks/beir-retrieval-quality/runner/run_benchmark.py selftest
```

## Capped validation

Use a fixed seed and explicit caps on an upstream dataset:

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

The generated `sample_manifest.json` records the selected boundary. Capped validation can verify installation, pipeline behavior, configuration, source-document mapping, and metric generation. It is not comparable to a published full-corpus result and cannot support a performance claim.

## Full-corpus result

The curated six-cell, maintainer-reported bundle is at [results/published/beir-three-full-corpus-2026-07-v1](../../results/published/beir-three-full-corpus-2026-07-v1/README.md). Inspect its scorecards, requested profiles, method, source locks, hardware boundaries, checksums, and strict-status limitations. The current bundle does not claim a completed independent public rerun or independent per-query recomputation.

## Local artifacts

Runs write manifests, query logs, task snapshots, latency, metrics, and resource evidence under `--work-dir`. Keep all runtime output outside Git.

See [Methodology](docs/methodology.md), [Local reproduction](docs/local-reproduction.md), and [Result interpretation](docs/result-interpretation.md).
