# Published Results

This directory contains only curated, approved benchmark result summaries. Raw runs, datasets, logs, and local diagnostic outputs must remain outside Git.

## Available bundles

- [Three-dataset full-corpus retrieval measurements](beir-three-full-corpus-2026-07-v1/README.md) (`beir-three-full-corpus-2026-07`): retrieval-quality-only results for SciFact, FiQA, and NFCorpus.
- [Four-corpus CPU retrieval measurements](beir-four-corpus-cpu-2026-08-v1/README.md) (`beir-four-corpus-cpu-2026-08`): retrieval-quality-only results for SciFact, NFCorpus, FiQA, and Quora on CPU. Dataset sources are listed in the [BEIR benchmark README](../../benchmarks/beir-retrieval-quality/README.md#dataset-sources).
- [CUAD clause finding, 840 test cells](cuad-test840-claude-2026-12-v1/README.md) (`cuad-test840-claude-2026-12`): end-to-end agent clause finding with three Claude models in three arms, scored with the official CUAD script.

Each bundle carries its own manifest, scorecards, profiles, reproduction instructions, and checksum inventory. Cite a bundle through a 40-character commit-pinned URL and verify `checksums.sha256` before reuse.
