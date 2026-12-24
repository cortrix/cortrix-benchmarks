# Reproducing these measurements

Everything here uses public files and the runner in this repository. Expect close, not identical, numbers: a new ingest builds its own vector graph, and the August bundle measured about 0.001-0.003 nDCG between two ingests.

1. **Get the corpora.** Follow steps 1 and 2 of the [August instructions](../beir-four-corpus-cpu-2026-08-v1/reproduction.md) for SciFact and NFCorpus. The archive hashes and query digests are the same and are listed in `manifest.json`.
2. **Build the server** from Cortrix core `e4c5c6acaeea448e742f54f0be5d165637326699`. Use the int8 ONNX files whose hashes are in `manifest.json`, and configure no LLM role.
3. **Ingest** each corpus into its own namespace, one file per document: the title, a blank line, then the text. Put the BEIR corpus id in the document metadata as `beir_corpus_id`. Wait until every task has finished.
4. **Score** each cell, from the repository root:

```bash
python3 benchmarks/beir-retrieval-quality/runner/query_only_eval.py <namespace> \
    --dataset scifact --max-queries 300 --top-k 10 \
    --profile bge_m3_rerank_baseline_v2 --timeout-seconds 300 \
    --base-url http://127.0.0.1:8420 --work-dir <work-dir>
```

For NFCorpus use `--dataset nfcorpus --max-queries 323`.

The published runner sends one query at a time. The measured round kept four in flight, so latency will differ.
