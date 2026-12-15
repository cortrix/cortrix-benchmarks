# License mapping

The repository uses the following path-based license mapping:

| Material | License |
| --- | --- |
| `benchmarks/beir-retrieval-quality/runner/**` | `Apache-2.0` |
| `benchmarks/beir-retrieval-quality/tests/**` | `Apache-2.0` |
| `benchmarks/beir-retrieval-quality/tools/**` | `Apache-2.0` |
| `benchmarks/cuad-clause-finding/runner/**` | `Apache-2.0` |
| `benchmarks/cuad-clause-finding/tests/**` | `Apache-2.0` |
| `benchmarks/cuad-clause-finding/tools/**` | `Apache-2.0` |
| `benchmarks/cuad-clause-finding/requirements.txt` | `Apache-2.0` |
| `benchmarks/nista-project-review/app/**` | `Apache-2.0` |
| `benchmarks/nista-project-review/runner/**` | `Apache-2.0` |
| `benchmarks/nista-project-review/tests/**` | `Apache-2.0` |
| `benchmarks/nista-project-review/tools/**` | `Apache-2.0` |
| `.github/workflows/**` | `Apache-2.0` |
| `requirements-dev.txt` | `Apache-2.0` |
| Markdown, CFF, schemas, curated results, and provenance | `CC-BY-4.0` |
| `benchmarks/cuad-clause-finding/prompts/**` and `benchmarks/cuad-clause-finding/cells/**` | `CC-BY-4.0` |
| `benchmarks/nista-project-review/prompts/**`, `questions/**`, `references/**` and `rubric/**` | `CC-BY-4.0` |

The `DCO` file is reproduced under its own verbatim-copy permission and is not relicensed by this mapping. Third-party material retains its own notices and terms.

The root [LICENSE](../LICENSE) and [Apache-2.0.txt](Apache-2.0.txt) contain the Apache License 2.0 text. [CC-BY-4.0.txt](CC-BY-4.0.txt) contains the Creative Commons Attribution 4.0 International legal code.

[AGPL-3.0-only.txt](AGPL-3.0-only.txt) is retained only as a historical reference for code revisions before this mapping changed. It does not apply to code in the current development line, and this repository is not dual-licensed.

Third-party datasets are not included and are not licensed by this mapping. The CUAD result bundle's prediction files contain short excerpts of CUAD v1 contracts, and the cell list `benchmarks/cuad-clause-finding/cells/test840.json` carries CUAD question ids, contract titles and category names; both remain under CUAD's own CC BY 4.0 terms (The Atticus Project, attribution in the bundle README); the upstream CUAD scoring script has no license and is not distributed. Quotations from the NISTA Major Projects data in `benchmarks/nista-project-review/references/**` remain under the Open Government Licence v3.0 (attribution in [NOTICE.md](../NOTICE.md)).
