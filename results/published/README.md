# Published Results

This directory contains only curated, approved benchmark result summaries. Raw runs, datasets, logs, and local diagnostic outputs must remain outside Git.

## Available bundles

- [Three-dataset full-corpus retrieval measurements](beir-three-full-corpus-2026-07-v1/README.md) (`beir-three-full-corpus-2026-07`): retrieval-quality-only results for SciFact, FiQA, and NFCorpus.
- [Four-corpus CPU retrieval measurements](beir-four-corpus-cpu-2026-08-v1/README.md) (`beir-four-corpus-cpu-2026-08`): retrieval-quality-only results for SciFact, NFCorpus, FiQA, and Quora on CPU. Dataset sources are listed in the [BEIR benchmark README](../../benchmarks/beir-retrieval-quality/README.md#dataset-sources).
- [SciFact and NFCorpus CPU rerun](beir-two-corpus-cpu-2026-12-v1/README.md) (`beir-two-corpus-cpu-2026-12`): the Embedding + Reranking cells for SciFact and NFCorpus, repeated in December 2026 on a newer Core commit with the August queries and retrieval parameters.
- [CUAD clause finding, 840 test cells](cuad-test840-claude-2026-12-v1/README.md) (`cuad-test840-claude-2026-12`): end-to-end agent clause finding with three Claude models in three arms, scored with the official CUAD script.
- [NISTA project review, 900 answers](nista-project-review-deepseek-2026-12-v1/README.md) (`nista-project-review-deepseek-2026-12`): an agent answering 150 questions about official UK project data, through a Cortrix application and with native file tools, DeepSeek Flash, three passes, graded by model judges.

Each bundle carries its own manifest, scorecards, profiles, reproduction instructions, and checksum inventory. Cite a bundle through a 40-character commit-pinned URL and verify `checksums.sha256` before reuse.
