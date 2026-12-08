# Methodology

This describes what the CUAD clause-finding benchmark measures and how, in the order of a run. Every behavior that decides a result is in `runner/` and `prompts/`; this document says what they do. The published measurements and the differences between how they were made and what `runner/` does are listed at the end.

## Dataset

CUAD v1 (Contract Understanding Atticus Dataset) by The Atticus Project is a set of 510 commercial contracts with expert labels for 41 clause categories, licensed under CC BY 4.0. The benchmark uses the test split of `data.zip` from the upstream repository, [github.com/TheAtticusProject/cuad](https://github.com/TheAtticusProject/cuad), commit `67faa0e6023b04fcaae6cc09497ab00e5d63a2a2`:

| File | Bytes | SHA-256 |
|---|---:|---|
| `data.zip` | 18,309,308 | `f8161d18bea4e9c05e78fa6dda61c19c846fb8087ea969c172753bc2f45b999a` |
| `test.json` inside `data.zip` | 7,378,232 | `007b6a40b0c65247f881627375c3d2e9b6aeeb5dfa89957494feed0765a1a073` |
| `evaluate.py` | 7,132 | `5c56ac9fc82fe56ef77616a1dffba0707e4366ba916f7ab5d3e4434013d0a624` |
| `category_descriptions.csv` | 8,987 | `7499950ee04d2ed2841c0f8ec2ef96b91be039bc2ea3c4edcc36334a465b1f36` |

The test split holds 102 contracts and 4,182 questions (41 per contract); 1,244 questions have at least one labeled span (2,643 spans). `evaluate.py` and `category_descriptions.csv` are scoring inputs only. The upstream repository declares no license for its code, so they are downloaded by the reader, checked against these digests, and never copied into this repository. The CUAD data is not distributed here except for short contract excerpts in the published prediction files.

## Cells

A **cell** is one contract and one clause category (one question of `test.json`). A session works on one cell. The question text has the form `Highlight the parts (if any) of this contract related to "<category>" that should be reviewed by a lawyer. Details: <description>`; the runner splits it into category and description.

### The 840-cell sample

The benchmark uses 840 of the 4,182 test questions, drawn by a fixed rule in `runner/sample_cells.py` that never reads a gold answer:

1. Sort the 102 contract tags and the 41 categories. A tag is `cuad-` plus the first 12 hex digits of the SHA-1 of the contract title.
2. Seed `random.Random(20261202)`. Draw a random order of the categories; the first 20 categories in that order get a quota of 21 contracts, the other 21 get 20. This gives 20 x 21 + 21 x 20 = 840.
3. Draw a second random order of the categories. For each category in turn, sort the contracts by (number of cells already assigned, a fresh random number) and take the first `quota` of them. Assigning least-loaded contracts first spreads the cells, so every contract holds 8 or 9 cells.

`cells/test840.json` is the result, sorted by question id. `sample_cells.py check` recomputes it from your copy of `test.json` and stops on any difference. Of the 840 cells, 244 have at least one labeled span (533 labeled spans) and 596 have none; a cell with no labeled passage is a real part of the task, and a correct answer for it is an empty list.

## One namespace per contract

For the Cortrix arm, `runner/ingest.py` uploads each contract's text as inline text with `POST /api/v1/documents` into its own namespace, named by the contract's tag. The document metadata is `{"tags": [tag], "cuad_title": title, "cuad_split": "test"}`, the filename is the title plus `.txt`. The run waits for every ingest task to finish and checks that each namespace holds exactly one document. A session is meant to read only its own contract: the first call names the namespace, the prompt requires later calls to keep it, and the session's recording proxy refuses everything except reads. The harness does not enforce the namespace: the proxy filters by method and path only, and `cortrix_query` accepts other namespaces. `later_queries_same_scope` in the session's first-call check records whether every later query kept the first call's `namespaces`; the bundle does not report a count of it.

A Cortrix server instance holds at most 64 namespaces by default (`max_namespaces_per_instance`). The study met this limit and used two instances; `ingest.py --instances N --shard K` cuts the sorted tags into N consecutive slices, and `run_cell.py` sends each cell to the instance holding its contract. The server was built from commit `62e6fd3` in its default configuration.

## The prompt

`prompts/task-cortrix.md` and `prompts/task-native.md` are the prompts, verbatim; they are filled with the contract title, tag, category and description, and (Cortrix arm) the exact first call. The prompt asks the agent to find every passage a lawyer would highlight for the category, to copy each passage character for character from the text the tools returned, to report the shortest such passage, and to rate each with a level:

| Level | Meaning in the prompt |
|---|---|
| 5 | the passage is the clause itself: it creates the right, duty or limit the category describes |
| 4 | part of the clause, but the clause may run on beyond it, or one condition is unclear |
| 3 | probably belongs to the category, but unsure |
| 2 | only touches the topic: a definition, a cross-reference, a heading or a table-of-contents entry |
| 1 | unlikely, reported only in case |

The reply must be JSON only: `{"spans": [{"text": "...", "level": 1-5}]}`, or `{"spans": []}`.

The category description handed to the agent has four characters replaced (`U+00A0` by a space, `U+2019` by `'`, `U+201C` and `U+201D` by `"`). Models retype tool arguments instead of copying them and wrote the plain characters for these, which retrieves different passages. Scoring reads the answers only and is not affected. The prompt gives no example, no hint about how many passages to expect, and no information about the scoring.

**Native arm.** The prompt says the full text is the file `contract.txt` in the current directory and allows Read, Grep and Glob. The runner writes the contract text to that file with every line longer than 1,000 characters split at the last space before the 1,000th character (the space is dropped); no other character changes. The file is alone in an otherwise empty working directory. A span that crosses a cut comes back with a line break where the space was; post-processing maps it back.

## First calls and the later-query rule

The first `cortrix_query` call of a Cortrix session must carry exactly these arguments; the prompt states the call and the runner checks it afterwards (a deviation is recorded, not enforced).

| Configuration | `query` | Other arguments |
|---|---|---|
| `tuned` (configuration A) | the category name | `namespaces=[tag]`, `granularity="chunk"`, `top_k=16`, `rerank=false`, `parent_expand_top_k=5`, `parent_max_bytes=32768` |
| `default` | the full CUAD question | `namespaces=[tag]`, `granularity="chunk"`, `top_k=16`; every other parameter at its default (reranking on) |

**Later queries.** After the first call the agent may call `cortrix_query` again with other wording. The prompt requires the same `namespaces` and, for `tuned`, the same `rerank`, `parent_expand_top_k` and `parent_max_bytes` as the first call. This is not enforced during the session. It is measured afterwards from the session's own tool calls (`rerank`, `parent_expand_top_k` and `parent_max_bytes`; the namespaces are not part of this count): in the 840 tuned sessions per model, later queries kept the configured parameters in 1,226 of 1,227 calls (Sonnet), 799 of 800 (Haiku) and 769 of 769 (Opus).

## How the tuned configuration was chosen

The choice was made on the **training** split, never on test cells. The training cells are the 41 questions of each of 20 contracts drawn from the 408 training contracts with seed 20261125: 820 cells. Two configurations that change only what the agent is told to send were compared with the default first call:

- **A**: the tuned configuration above (`rerank=false` on every query of the session).
- **B**: the same as A, with `rerank` left at its default (on).

The selection rule was fixed in the driver code before any training result of A or B was read: choose B only if, for at least two of the three models, the 95% interval of the paired AUPR difference B - A on the training cells lies entirely above zero; otherwise choose A, which is faster and cheaper. One configuration is used for all three models. The test cells take no part in the choice. (The order of events is a maintainer statement; this repository cannot show it independently.)

This repository does not record how A's own values were chosen (the category name as the query, `top_k=16`, five parent sections, 32 KiB), or when they were frozen relative to the native and default test runs. The rule above compares A with B only. What the bundle does record is the run dates: the native and default test sessions ran on 2026-12-02 and 2026-12-03, and the tuned test sessions started on 2026-12-04, after those runs had finished. Whether A's values were fixed before the native and default test results were seen is not shown here.

Training results, maintainer-reported (training sessions and scores are not part of the published bundle; paired cell bootstrap, 2,000 draws, seed 20261204; cells paired where the default, A and B sessions were all valid: 819 Sonnet, 820 Haiku, 818 Opus):

| Model | AUPR default | AUPR A | AUPR B | B - A, percentage points, 95% interval |
|---|---:|---:|---:|---|
| Sonnet 5.5 | 0.511 | 0.494 | 0.473 | [-6.3, +1.7] |
| Haiku 5.5 | 0.392 | 0.432 | 0.408 | [-7.3, +2.5] |
| Opus 5.5 | 0.493 | 0.513 | 0.521 | [-3.4, +5.2] |

No interval lies above zero, so the rule selects A. Median session time on the training cells was 11.7 to 12.2 seconds with A and 30.4 to 38.2 seconds with B.

## Session isolation

Each session is a new Claude Code process in a new, empty working directory (the native arm's directory holds only `contract.txt`), started with these controls:

- `--tools ""` for the Cortrix arm (no built-in tool) and `--tools Glob,Grep,Read` for the native arm; `--allowedTools` names the allowed tools; the Cortrix arm denies every other tool of `cortrix-mcp` by name, so only `cortrix_query`, `cortrix_list_documents`, `cortrix_document_status` and `cortrix_find_documents` are visible;
- `--strict-mcp-config` with a configuration file that holds exactly the `cortrix` server (none for the native arm); `--setting-sources ""`; `--restricted`; `--disable-slash-commands`; `--no-chrome`; `--no-session-persistence`; `--permission-prompts none`;
- a settings file that disables hooks and the built-in plugins and turns automatic memory off;
- an environment limited to HOME (the user's own login), locale variables, a minimal PATH, a temporary directory inside the session folder, and `CLAUDE_CODE_DISABLE_CLAUDE_MDS=1`, `CLAUDE_CODE_DISABLE_AUTO_MEMORY=1`, `DISABLE_AUTOUPDATER=1`; no credential is copied;
- effort `high`; a 900-second limit per session; a 120-second HTTP timeout and a 60-second tool timeout for `cortrix-mcp`.

The Cortrix arm's access to the server goes through a **recording proxy** (`runner/query_recorder.py`), one per session. It forwards only `GET /api/v1/*` and `POST /api/v1/query`; everything else is refused with HTTP 403, recorded, and invalidates the session. It records every request and the raw response of every query.

After the session, the harness checks it against the session's own `init` event and result, not against what the command line asked for. Every check must pass or the session is invalid: model equals the requested model for the whole session; tool table exactly as allowed; the `cortrix` server connected (Cortrix arm) or no MCP server (native arm); working directory as expected; no skills, slash commands or plugins; client version as recorded; no `AGENTS.md`, `CLAUDE.md`, `CLAUDE.local.md` or `.claude` in any parent of the working directory; no permission denial; no built-in tool call (Cortrix arm) or no call outside Read, Grep and Glob and no path outside the working directory (native arm); no refused request, no channel fault, no rate-limit block, a clean exit and a non-empty answer. The `init` event does not expose CLAUDE.md files or memory, so their absence rests on the environment variables, the flags and the settings above, and the size of the first turn's context is recorded as a cross-check. The login method is recorded and does not gate a session.

A session that is invalid is written down and never retried; the batch stops. In the published run all 7,560 sessions were valid.

## Post-processing

`runner/postprocess.py` turns the final answer into scored predictions:

1. Parse the answer as JSON (`{"spans": [...]}`); a fenced block is accepted and recorded; anything else is an invalid answer with no spans.
2. **Verbatim check.** Every span's text must be a substring of the CUAD contract text (the `context` of `test.json`). If it is not, the harness tries a whitespace-normalized match (runs of whitespace collapsed to one space on both sides) and, on a hit, maps it back to the exact original substring. Otherwise the span is discarded and counted; a span with a missing text or a level outside 1 to 5 is discarded as malformed.
3. A text reported more than once keeps its highest level.

## Confidence to probability

The official script counts a prediction when its probability is greater than a threshold, so levels become probabilities:

| Level | Base probability |
|---|---:|
| 5 | 0.90 |
| 4 | 0.75 |
| 3 | 0.60 |
| 2 | 0.35 |
| 1 | 0.15 |

Each base is shifted by a rank-based offset of at most +/-0.04, so no level's band touches the official 0.5 boundary. The **working point** (the answer the agent commits to) is therefore exactly levels 3 to 5, probability above 0.5. The offset orders passages inside one level, across all cells of the run being scored: for each level, all passages of all cells are ranked by the passage's retrieval score, best first, with the rank r of n passages mapped to an offset `0.04 x (1 - 2r/(n-1))` (+0.04 for the first, -0.04 for the last, 0 when n = 1). The retrieval score of a passage is the highest `rerank_score` (or `score` when the server returned none) among the raw hits of the session's queries whose passage or parent section contains the span after whitespace normalization; a span with no such hit ranks last in its level, and ties are broken by question id and text. The raw hits come from the recording proxy, because the compact result `cortrix-mcp` hands to the model carries document-level scores only. The native arm has no retrieval score, so inside a level it is ordered by question id and text, which carries no information about correctness. Because ranks are computed over all sessions of a run, the scorer needs all of them at once.

## Scoring

`runner/score.py` writes a folder in the layout the official script expects (`evaluate.py`, `category_descriptions.csv`, a `data/test.json` holding exactly the scored questions, and `trained_models/roberta-base/nbest_predictions_.json` holding the predictions), runs `python evaluate.py` in it, then imports the same unmodified module for per-question counts at the 0.5 threshold. The official script reports pooled numbers only; the per-cell counts the paired statistics need are derived from its own functions: for one question, `compute_precision_recall` gives precision and recall, from which true positives (recall times the number of labeled spans), false negatives and false positives follow.

The official numbers are AUPR over the curve of thresholds 0.99, 0.98, ... 0.01, 0.001 and 0 (pooled over the scored cells), and precision at 80% and 90% recall. A prediction matches a labeled span when the Jaccard index of their lowercased word sets (after removing `. , ; :` and turning `/` into a space) is at least 0.5; for questions whose id contains "Parties", a labeled span contained in the prediction also matches. A labeled span matched by any prediction is a true positive, otherwise a false negative; a prediction matching no labeled span is a false positive; for a question without labeled spans, every prediction is a false positive.

`runner/cuad_metrics.py` is an independent reimplementation of these counts and of the curve. The scorer compares it with the official script on every run (per-cell counts, pooled precision and recall, AUPR and precision at recall) and stops on any difference; the published per-cell tables were produced with the official script's own `get_preds`, `get_jaccard` and threshold list, and the AUPR and precision at recall computed from them equal the lines the official script prints. The reimplementation exists because the upstream script cannot be vendored and because the paired statistics need counts at every threshold.

## Statistics

**AUPR (primary).** For each model, the pooled counts at the 101 thresholds are summed over cells, and AUPR is computed from the sums. Differences between arms use a paired cell bootstrap: 2,000 draws, each drawing 840 cells with replacement and applying the same cells to all arms; the interval is the 2.5th and 97.5th percentile of the difference in AUPR (percentage points), and the share of draws with a positive difference is reported. Seed 20261205 with `numpy.random.default_rng`, one generator for the whole analysis (Sonnet, Haiku, Opus in that order). AUPR and the selection rule for the tuned configuration were fixed in the study plan before the test results were read.

**False alarms (post hoc).** The primary metric was AUPR; this comparison was chosen after the primary results were known. For each model, per cell, the number of false positives at the 0.5 threshold of the Cortrix arm minus that of the native arm. Reported: totals, the number of cells with fewer and with more false positives, a two-sided exact sign test over the cells where the counts differ, and a bootstrap 95% interval of the total difference (resample the 840 per-cell differences with replacement 2,000 times, seed 20261207, `random.Random`). The same comparison for true positives is reported alongside. It is run for the tuned and for the default first call.

**Cross-model spread (post hoc).** Tuned arm against native tools: per cell, the range (maximum minus minimum) of false positives across the three models, compared by sign test; the gap in total false positives between the most and the least false-alarming model, with a cell bootstrap interval for the difference of the gaps (2,000 draws, seed 20261207); the range of recall across models on the 244 cells with a labeled span; and the number of cells where all three models agree on reporting something versus nothing.

**Tokens and time.** Tokens per session are new input plus cache reads plus cache writes as the client reports them; output tokens are not included. Time is the wall-clock time from process start to exit. Cost is the client's own `total_cost_usd`, a list-price equivalent. Medians over sessions, also by contract length in characters (the buckets in the results README), are descriptive; no significance test is run on them.

## Published measurements and this runner

The published sessions ran before this runner was written for publication. The runner is a port that keeps every behavior that affects results (prompts, first calls, post-processing, probabilities, scoring, statistics). The prompts and first calls it renders were compared byte for byte with the prompts and first calls of the published sessions of all three arms and three models (a maintainer check; the session files are not published), the sample was recomputed from the CUAD data, and the counts were compared with the official script; the sessions themselves were not rerun with it. What differs:

- **`cortrix-mcp` build.** The measured sessions used a local build of `cortrix-mcp` made from commit `62e6fd3` plus a commit that adds the `granularity` parameter to `cortrix_query` ([`8bdc877dd3f26b59178193c9721c6659f46636f6`](https://github.com/cortrix/cortrix/commit/8bdc877dd3f26b59178193c9721c6659f46636f6), which is not on any branch of the public repository). Over `cortrix-mcp/src` the maintainers found it identical to the public commit `8cf7e8b97cda14b8f87aa8169e74fb78122414e7` ("feat(mcp): add granularity parameter to cortrix_query"), which this repository pins for reproduction; GitHub still shows the measured commit at the link above. A reader can also check: `git diff 62e6fd3 8cf7e8b -- cortrix-mcp/src` shows only the addition of the `granularity` parameter to `cortrix_query`.
- **Recording proxy.** The measured sessions went through a read-only relay with the same allow-list, one per server instance, and the harness matched its log to a session by time window and namespace. `runner/` starts one proxy per session, so the log is the session's own. The raw hits, and so the within-level order, come from the same kind of record.
- **Server topology.** The study held 122 contracts (the 102 test contracts and 20 training contracts) on two instances; `ingest.py` holds the 102 test contracts on two instances. Which instance holds which contract differs; each contract is still alone in its own namespace.
- **Client.** The study ran a copy of Claude Code 2.1.332 whose SHA-256 it verified. The runner checks the version string and records the binary's SHA-256 in `started.json`. The study used a subscription login; the runner does not gate on the login method.
- **Environment.** The study set a fixed PATH; the runner puts the directory of the `claude` binary first.
- **Scoring environment.** Python 3.12.13, numpy 2.5.5, pandas 3.1.1, scikit-learn 1.9.1.
- **Session driver.** The study ran four sessions in parallel and kept a contract's sessions apart in time; `run_cell.py` runs sessions one at a time.
