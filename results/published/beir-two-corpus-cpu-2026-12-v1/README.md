# SciFact and NFCorpus CPU rerun, December 2026

Two cells measured on 2026-12-23 against Cortrix core `e4c5c6acaeea448e742f54f0be5d165637326699`, a commit on `main`, not a release. Each repeats one cell of the [August bundle](../beir-four-corpus-cpu-2026-08-v1/README.md): same corpus archive, same queries, same retrieval parameters, same metrics. No LLM stage runs at ingest or at query time.

The August bundle is untouched. Its values stand for the build it measured.

## Results

Embedding + Reranking, `bge_m3_rerank_baseline_v2`. Every judged test query was evaluated: 300 for SciFact, 323 for NFCorpus. No request failed and none was retried.

| Corpus | Metric | August 2026 | December 2026 | Difference | Relative |
|---|---|---|---|---|---|
| SciFact | nDCG@10 | 0.6184 | 0.7134 | +0.0950 | +15.4% |
| SciFact | Recall@10 | 0.8111 | 0.8428 | +0.0317 | +3.9% |
| NFCorpus | nDCG@10 | 0.3121 | 0.3431 | +0.0310 | +9.9% |
| NFCorpus | Recall@10 | 0.1569 | 0.1678 | +0.0109 | +6.9% |

## What differs between the two rounds

| | August 2026 | December 2026 |
|---|---|---|
| Core commit | `79a4eb17c62521338d1ac47a9749e6230e87e69b` | `e4c5c6acaeea448e742f54f0be5d165637326699` |
| Model precision | ONNX fp32 | ONNX int8 |
| Queries in flight | 1 | 4 |
| CPU | 2 x Intel Xeon Silver 4110 | Same model, container limited to 16 CPUs and 16 GiB |
| Ingest | August namespaces | Ingested again |

What stayed the same: the corpus archives, checked by SHA-256; the query subset, checked by the published digest; `top_k` 50 in the request, collapsed to the first 10 distinct documents for scoring; and the metric definitions.

## What you must know before quoting any of this

- The gain over August cannot be attributed to any single change. Between the two rounds the build moved by 445 commits, the models went from fp32 to int8, the client went from one query at a time to four in flight, the container was limited to 16 CPUs, and the corpora were ingested again.
- Two of the four August corpora were measured again. FiQA and Quora were not, so this is not a statement about BEIR as a whole. In August, reranking lowered nDCG@10 on Quora; whether it still does was not measured.
- One ingest per corpus and one pass over the queries. The August bundle measured a spread of about 0.001-0.003 nDCG between two ingests of the same corpus; both nDCG differences here are well above it. The August round did not keep per-query results, so no paired test against it is possible.
- Measured at top_k=10 with a retrieval depth of 50. Deeper cutoffs were not scored.
- Latency was recorded while other workloads shared the host and with four queries in flight. It is here for completeness and must not be read as server performance or compared with August.
- The build is a commit on main, not a release. The container is the v1.0.0-rc.2 image with the server binary replaced by one built from the measured commit.
- These are maintainer-reported measurements, not an independent rerun. This bundle reports one arm and is not the full set of request shapes tried in the round.

The highest published SciFact and NFCorpus scores are still the August Full Stack cells, 0.7784 and 0.3772 nDCG@10. Those use an LLM at ingest and at query time, so they are a different configuration and not a baseline for this table.

## What these numbers are not evidence of

- answer quality of any system built on top of retrieval
- production throughput, latency or capacity under concurrent load
- security, privacy or compliance properties
- competitive ranking against other retrieval systems
- business outcomes of any kind

## Provenance

Models are pinned by content hash in every scorecard. The August hashes differ because the precision differs; the tokenizers are identical.

The scores were computed from the stored responses with the published runner's own functions, and a separately written implementation gave the same values. Per-query results are kept by the maintainers. They are not published here because this repository does not carry dataset-derived material.

## Files

| File | Contents |
|---|---|
| `manifest.json` | Build, datasets, arm, declared cell count, protocol, limitations |
| `summaries.json` | Headline metrics next to the August values |
| `scorecards/` | One file per measured cell |
| `reproduction.md` | How to rerun each cell |
| `checksums.sha256` | SHA-256 of every file above |

Verify with:

```
python3 benchmarks/beir-retrieval-quality/tools/validate_measurement_bundle.py \
    results/published/beir-two-corpus-cpu-2026-12-v1
```
