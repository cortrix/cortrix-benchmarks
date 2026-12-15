# Notice

Cortrix Benchmarks contains benchmark runner code, methodology, schemas, provenance, and curated result artifacts.

This repository references third-party benchmark suites and datasets but does not distribute their corpus, query, qrels, archive, or derived fixture files, with one exception stated below. Users must obtain datasets from their upstream sources and comply with the applicable terms.

Exception: the result bundle `results/published/cuad-test840-claude-2026-12-v1` contains, in its `predictions/` files, short spans of contract text that agents returned from the CUAD v1 test split, and `benchmarks/cuad-clause-finding/cells/test840.json` lists the 840 sampled cells with their CUAD question ids, contract titles and category names (no labels and no contract text). CUAD v1 is by The Atticus Project and licensed under CC BY 4.0 (Hendrycks, Burns, Chen and Ball, "CUAD: An Expert-Annotated NLP Dataset for Legal Contract Review", 2021). The expert labels, the dataset archive and the upstream scoring script, which carries no license, are not distributed.

NISTA data: the `nista-project-review` benchmark uses NISTA (UK National Infrastructure and Service Transformation Authority) Major Projects Annual Report data, published on GOV.UK under the Open Government Licence v3.0 (https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/). Contains public sector information licensed under the Open Government Licence v3.0. The data files are not stored in this repository; `benchmarks/nista-project-review/runner/data/fetch_nista.py` downloads and verifies them. Short quotations from the files appear in the reference answers and judging criteria of that benchmark, and will appear in the recorded answers of its result bundles.

Code in the current development line and non-code material use different licenses: code uses Apache-2.0, while documentation, schemas, curated results, and provenance use CC-BY-4.0. Historical code revisions remain under their original AGPL-3.0-only terms. See [LICENSES/README.md](LICENSES/README.md).

The repository's `DCO` file is reproduced under its own verbatim-copy permission and is not relicensed by this mapping. Third-party material retains its own notices and terms.
