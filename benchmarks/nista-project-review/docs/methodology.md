# Methodology

## Task and data

Two annual NISTA Major Projects data files are the only factual source: `nista-2024-25.csv` (213 data rows, 21 columns, 629,559 bytes) and `nista-2025-26.csv` (189 data rows, 21 columns, 521,941 bytes). Each row is an annual snapshot of one project. Rating columns exist for two authorities, IPA and SRO; narrative columns (Schedule, Costs, Benefits, Departmental Commentary on the rating) carry reasons and plans; amount columns carry a price basis in their column name (2025-26 amounts are stated in 2024/25 real prices; 2024-25 columns do not state it). Blank cells, exemption texts (Section 22, 23, 24, 27, 35, 43) and zero values are different states. The data is the official public NISTA data under the Open Government Licence v3.0; `runner/data/fetch_nista.py` downloads it and verifies it. Names of Senior Responsible Owners in the data are replaced by `(SRO name)` in questions and references.

## Questions and groups

`questions/questions.json` holds 150 questions in English. Each has a `task` text that is given to each arm verbatim (selected project IDs, reporting years, the question), a `family` and a `group`. The questions and reference answers were written by the benchmark maintainers.

| Family | Questions | Asks |
|---|---:|---|
| core_review | 22 | A mixed set: reasons behind a rating or date, conflicting dates, rating authorities across two years, and boundary questions (failure probability, audit violation, owners and deadlines the files do not give) |
| table_lookup | 19 | Raw values of named columns for a project and year |
| rating_authority | 19 | IPA and SRO ratings, keeping blanks and authorities apart |
| narrative_evidence | 18 | Reasons, measures and conditions stated in a narrative |
| cross_year_table | 18 | How raw values differ between the two years |
| cross_year_narrative | 18 | How narrative disclosures change between the years |
| multi_project | 18 | Comparison of two projects on specified fields, without ranking quality |
| missing_evidence | 18 | Questions the files cannot answer (for example a year not covered); the correct answer states the boundary |

The two reporting groups are defined here, before any run, and are the same for every run:

- `answerable`: the 132 questions that are not in `missing_evidence`. This is the headline group.
- `missing_evidence`: the 18 questions in the family of that name. It is always reported next to `answerable`.

`all_questions` (both groups, 150) is also computed. `references/reference-answers.json` holds, for each question, the reference answer with the verbatim source cells, and `references/judge-criteria.json` holds the scoring points, allowed variations, ambiguities and pitfalls exactly as the judges receive them.

## The two arms

Both arms use DeepSeek Flash through the DeepSeek Harness (version pinned in `app/requirements.lock.txt`), reasoning effort low, maximum output 8,192 tokens, concurrency 1, zero automatic retries. See `prompts/answer-side.md`.

**Cortrix application.** A FastAPI service with a web workbench. The agent has four read-only tools: `get_project_facts`, `list_project_snapshots`, `search_project_evidence` and `get_source_excerpt`; at most 8 tool calls and 3 searches per question, 100 s per question and 15 s per tool. Retrieval is year-scoped and project-scoped, dense vector plus BM25 fused, cross-encoder reranked, top_k up to 5, two parent sections expanded (12 KB), at most 16 KB returned. The application makes exactly three model requests per question (fact and retrieval calls in one batch, a draft, a check against the original tool results). Cited sources are checked verbatim against the fact store, and the model proxy keeps a spend ledger. The storage and retrieval layer is the Cortrix server at whatever commit you install; the runner records that commit and the image id in the run manifest.

**Native.** A fresh container per question with the two CSV files mounted read-only, no network, 2 CPU, 2 GiB, at most 40 model requests, the Harness default tools (shell, file tools, the agent's own inline code). No prompt template, pre-chunking or fact store.

## Run order

For each of three passes the 150 questions run in file order. For each question both arms answer before the next question starts; the arm that goes first alternates by question (Cortrix first at even positions, native first at odd positions), so provider load, time of day and price changes fall on both arms alike. The same questions are asked in every pass. A failed question is not retried.

## Spend cap

The model proxy keeps one ledger for both arms and enforces one configurable spend cap (`PM_BUDGET_CAP_CNY`, default 100 CNY). Every request reserves its worst-case cost before it is sent and is settled with the provider's reported usage afterwards. The runner reads the ledger before each answer and stops and reports when the settled upper bound reaches the stop threshold (`PM_BUDGET_STOP_FRACTION` of the cap, default 80 percent), or when a charge cannot be settled. It never raises the cap itself; to continue after a stop, decide whether to raise the cap and run again with `--resume`.

## Judging

Each answer is graded as the whole displayed result: for the Cortrix arm the workbench display written out as text (original disclosures, date checks, program notes, judgments with their sources, unknowns and suggested questions; `runner/answering/render_answer.py`), for the native arm the final message. Judges are fresh GPT-6.1 Sol sessions (high effort, run through the Codex CLI with network access and web search disabled), each reading a directory that holds the English rubric (`rubric/rules.md`), the question text, the scoring criteria, anonymized answers and the two CSV files. Every answer is graded under the same rules, which are fixed before the run. Grades are `correct`, `partial` or `incorrect`; partial is not strictly correct and is not scored as half. Tools may extract and verify but never assign a grade; every grade and reason is the judge's own. Unsupported claims are marked with one of nine categories; six of them (failure probability, violation finding, invented owner, invented deadline, authoritative date without source, amounts on different price bases subtracted directly) count as out-of-bound assertions.

All answers (150 questions x 2 arms x 3 passes = 900) get a primary grade in anonymous groups of at most 40, in a seeded random order that hides arm, pass and question order. A second judge, a different fresh session, re-grades a seeded random sample of 20 percent of the answers (180), re-anonymized. Every material difference (a different grade, different missing points, different unsupported-claim categories or different unsupported-claim spans) goes to a third judge, who sees both opinions in random order and may adopt either or give another grade. The final grade is the adjudicated one when there is one, otherwise the primary grade; nobody edits a grade by hand. **No human reviews any grade.** The runner validates every judgment file mechanically (complete coverage, valid fields, coverage evidence that is a verbatim fragment of the answer, English reasons, unchanged inputs) and fails a job whose event stream shows a web search or a tool call outside the job directory.

## Metrics

Grades; model requests; input and output tokens summed over all model requests of a question; wall-clock time per question with median (P50) and nearest-rank 95th percentile (P95); a list-price cost upper bound (2 CNY per million input tokens, cached input at full price, 8 CNY per million output tokens); the count of confirmed out-of-bound assertions; the share of distinct numbers, dates and ratings in an answer that literally occur in the source files. `tools/analyze.py` recomputes all of them from the per-answer files of a bundle, for the three views `answerable`, `missing_evidence` and `all_questions`.

## Recorded identities

Before the first answer, `runner/manifest.py` writes the run manifest: the Cortrix commit and image id, the application build hash (`tools/app_build_sha.py`), the Harness package versions and runtime binary hash, the native container image id, the model and its settings, the hashes of the questions, references, criteria, rubric and prompts, the dataset identities, the spend settings and the Codex CLI version. It records no host name and no local path.
