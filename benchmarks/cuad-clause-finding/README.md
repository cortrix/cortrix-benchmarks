# CUAD Clause-Finding Benchmark

This benchmark measures how well an agent finds a contract clause. Given one contract and one of the 41 clause categories of the CUAD dataset, the agent finds every passage of the contract that a lawyer would highlight for that category and returns each as a verbatim span with a confidence level from 1 to 5, or returns nothing when the contract has none. The spans are scored with CUAD's official `evaluate.py`, unmodified, against the expert labels of CUAD v1 (The Atticus Project, CC BY 4.0).

It compares agents that read the contract in two ways:

- **Through Cortrix** (`--arm cortrix`): the contract is stored in Cortrix, one namespace per contract, and the agent reads it through four read-only `cortrix-mcp` tools. The first call is fixed: `--config tuned` (the default) is the tuned first-call configuration of the study, `--config default` sends the full CUAD question with `granularity="chunk"` and `top_k=16`, other parameters at their `cortrix-mcp` defaults (reranking on).
- **Native tools** (`--arm native`): the agent gets the contract as one text file in an empty working directory and may use only Read, Grep and Glob.

The harness runs Claude Code sessions. The two arms share the task text, the level scale, the reply format, the isolation checks and the scoring. They differ in the tool surface and the instructions about it in the prompt. In the published run they also differ in run day, so the arm is not the only variable there; see the bundle README. The measured results of three Claude models on 840 test cells are in [results/published/cuad-test840-claude-2026-12-v1](../../results/published/cuad-test840-claude-2026-12-v1/README.md). They are maintainer-reported; this repository lets you recompute them from the published per-cell files and the published predictions, and rerun a few cells yourself.

## What is here

| Path | Content |
|---|---|
| `runner/` | Python scripts: data preparation, ingest, session runner, post-processing, scoring, analysis |
| `prompts/` | The two task prompts, verbatim |
| `cells/test840.json` | The 840 sampled cells: contract title, category, question id, tag, contract length. No gold answers |
| `docs/methodology.md` | What is measured and how, step by step |
| `docs/result-interpretation.md` | Limitations and what the results do not show |
| `tests/` | Offline tests; no model, no server, no CUAD data |
| `tools/` | `validate_bundle.py` (bundle checks), `tier_only_aupr.py` (AUPR without within-tier order) |
| `requirements.txt` | `numpy` for analysis and scoring; `pandas` and `scikit-learn` for the official script |

The upstream CUAD data and the official `evaluate.py` are **not** in this repository. CUAD's code carries no license, so the scorer downloads nothing and copies nothing: you download the files from the pinned upstream commit, and the scorer checks their SHA-256 before running them.

## Requirements

- Python 3.10 or later. Create and activate a virtual environment first, then install the requirements into it:

  ```bash
  python3 -m venv .venv
  source .venv/bin/activate
  python -m pip install -r benchmarks/cuad-clause-finding/requirements.txt
  ```

  Run every command below with that interpreter (`python` while the environment is active). The `cortrix-mcp` console script installed below must come from the same environment.
- The CUAD files from [github.com/TheAtticusProject/cuad](https://github.com/TheAtticusProject/cuad) at commit `67faa0e6023b04fcaae6cc09497ab00e5d63a2a2`: `data.zip`, `evaluate.py`, `category_descriptions.csv`. `python benchmarks/cuad-clause-finding/runner/prepare_data.py --urls` prints the URLs, sizes and SHA-256 values.
- For the Cortrix arm: a Cortrix server built from commit [`62e6fd3`](https://github.com/cortrix/cortrix/commit/62e6fd3d04c87f8ece320f74832cf5df59a896bd) in its default configuration (later commits change the query path), and `cortrix-mcp` from commit [`8cf7e8b`](https://github.com/cortrix/cortrix/commit/8cf7e8b97cda14b8f87aa8169e74fb78122414e7). See the next two subsections.

  A server instance holds at most 64 namespaces by default and the benchmark needs one per contract, so the 102 test contracts need at least two instances; that is why the full run uses several instances. The measured `cortrix-mcp` build is commit `8bdc877`, which is not on any branch; over `cortrix-mcp/src` the maintainers found it identical to this pin; see the bundle manifest.
- Claude Code 2.1.332 (`claude --version`), logged in. The study disabled the auto-updater; set `DISABLE_AUTOUPDATER=1` yourself. This client version is pinned. The runner refuses another version unless you pass `--allow-client-version-mismatch`; the runner then records the version it found and nothing else marks the run, so state the client version when you compare it with the published results.
- A working directory outside any directory that contains `AGENTS.md`, `CLAUDE.md` or a `.claude` folder, your home directory included. The isolation check looks at every parent of a session's directory and marks the session invalid if it finds one.

Sessions spend model usage. A dry run starts nothing and costs nothing.

### Build and start the Cortrix server

You need Git, Docker with Docker Compose, `curl`, and local space for the image, the build cache and about 1.17 GB of model assets. Clone the repository, check out the pinned commit, then build and start the stack with the Docker Compose file the repository ships:

```bash
git clone https://github.com/cortrix/cortrix.git
cd cortrix
git checkout 62e6fd3d04c87f8ece320f74832cf5df59a896bd
CORTRIX_SOURCE_REVISION="$(git rev-parse HEAD)" CORTRIX_HTTP_PORT=8080 \
  docker compose -f deploy/docker-compose.yml up --build --wait
curl -fsS http://127.0.0.1:8080/api/v1/system/health/ready
```

The image is built from `deploy/Dockerfile`; Compose waits until the API, the embedding model and the reranker model are ready. The server listens on `127.0.0.1` only and has no authentication. Nothing else needs configuring: the benchmark uses the server's default configuration, which loads both the embedding model and the reranker. The `tuned` arm turns reranking off per query (`rerank=false` in its first call), so that needs no server setting; the `default` arm leaves reranking on.

On the first start the server downloads about 1.17 GB of model assets (the embedding model and the reranker), so the machine needs network access to the model sources and the first start can take several minutes. Later starts reuse the `cortrix-data` Docker volume. The Quick Start fixture also creates a namespace named `demo`, which counts toward the 64-namespace limit. To stop the server, run `docker compose -f deploy/docker-compose.yml down` in the same directory; add `--volumes` to delete the data and the downloaded models too.

The port is arbitrary: the examples use `8080` because it is the scripts' default `--base-url`. Use any free port and pass the same URL to `ingest.py` and `run_cell.py`. For a second instance, start another stack from the same clone on another port with its own Compose project name, for example `CORTRIX_HTTP_PORT=8081 docker compose -p cortrix-2 -f deploy/docker-compose.yml up --build --wait`.

### Install `cortrix-mcp`

```bash
python -m pip install "git+https://github.com/cortrix/cortrix.git@8cf7e8b97cda14b8f87aa8169e74fb78122414e7#subdirectory=cortrix-mcp"
```

This installs the `cortrix-mcp` console script into the active virtual environment. `run_cell.py` looks for it on `PATH`, so keep the environment active when you run the benchmark, or pass the script's full path with `--mcp-command /path/to/.venv/bin/cortrix-mcp`.

## Check everything without a model

```bash
python benchmarks/cuad-clause-finding/runner/prepare_data.py --zip <path>/data.zip --out-dir <data dir>
python benchmarks/cuad-clause-finding/runner/sample_cells.py check --test-json <data dir>/test.json
python -m unittest discover -s benchmarks/cuad-clause-finding/tests
python benchmarks/cuad-clause-finding/tools/validate_bundle.py results/published/cuad-test840-claude-2026-12-v1
```

`prepare_data.py` verifies the size and SHA-256 of `data.zip` and of `test.json`. `sample_cells.py check` recomputes the 840-cell draw from the data and compares it with `cells/test840.json`. The tests run offline; set `CUAD_EVALUATE_PY` and `CUAD_CATEGORY_DESCRIPTIONS` to the upstream files to let them also compare the reimplementation with the official script on random inputs. The last command recomputes the published analysis.

## Rerun a few cells

A bounded rerun checks that your installation reproduces the pipeline end to end. It does not reproduce the published numbers: a sample of a few cells is far too small, and a session is not deterministic. The first 6 cells of `cells/test840.json` belong to one contract, so one instance and one ingest are enough.

1. Start a Cortrix server as described above (commit `62e6fd3`, default configuration) at `http://127.0.0.1:8080` and ingest the contract of those cells. To ingest the contracts of chosen cells instead of the first N, repeat `--cell <cell id>` with the `qa_id` values of `cells/test840.json` (the same ids `run_cell.py --cell` takes). It combines with `--limit-cells` (the union is ingested), `--instances` and `--shard`:

   ```bash
   python benchmarks/cuad-clause-finding/runner/ingest.py --test-json <data dir>/test.json \
     --out-dir <work dir>/ingest --base-url http://127.0.0.1:8080 --instances 1 --limit-cells 6
   ```

2. Look at exactly what would run. This prints the command, the MCP configuration, the environment keys and the prompt for each cell, and starts nothing:

   ```bash
   python benchmarks/cuad-clause-finding/runner/run_cell.py --test-json <data dir>/test.json \
     --work-dir <work dir> --arm cortrix --config tuned --model haiku --limit-cells 6 --dry-run
   ```

3. Run the same cells in both arms, for example with Haiku (6 sessions per arm). `run_cell.py` also takes `--claude <path>` for a Claude Code binary that is not `claude` on `PATH`, and `--mcp-command <path>` for a `cortrix-mcp` script that is not on `PATH`:

   ```bash
   python benchmarks/cuad-clause-finding/runner/run_cell.py --test-json <data dir>/test.json \
     --work-dir <work dir> --arm cortrix --config tuned --model haiku --limit-cells 6 --base-url http://127.0.0.1:8080
   python benchmarks/cuad-clause-finding/runner/run_cell.py --test-json <data dir>/test.json \
     --work-dir <work dir> --arm native --model haiku --limit-cells 6
   ```

   Nothing is retried. A session that fails an isolation check is written down as invalid, the batch stops, and `<session>/metrics.json` says which check failed.

4. Score each arm. The scorer pairs on valid sessions and assigns probabilities over exactly the sessions it scores:

   ```bash
   python benchmarks/cuad-clause-finding/runner/score.py sessions --test-json <data dir>/test.json \
     --evaluate-py <path>/evaluate.py --category-descriptions <path>/category_descriptions.csv \
     --python <python with numpy, pandas and scikit-learn> \
     --sessions <work dir>/sessions/tuned-haiku --paired-with <work dir>/sessions/native-haiku \
     --out <work dir>/score-tuned-haiku
   ```

   With only a few cells, AUPR and precision at recall are not meaningful; read the per-cell counts in `scores.json` and the spans in each session's `postprocess.json`.

### Smoke test

To check cheaply that the setup works, run 2 cells in 2 arms for one model, which is 4 sessions. The first 2 cells belong to one contract, so one instance and one ingest are enough:

```bash
python benchmarks/cuad-clause-finding/runner/ingest.py --test-json <data dir>/test.json \
  --out-dir <work dir>/ingest --base-url http://127.0.0.1:8080 --instances 1 --limit-cells 2
python benchmarks/cuad-clause-finding/runner/run_cell.py --test-json <data dir>/test.json \
  --work-dir <work dir> --arm cortrix --config tuned --model haiku --limit-cells 2 --base-url http://127.0.0.1:8080
python benchmarks/cuad-clause-finding/runner/run_cell.py --test-json <data dir>/test.json \
  --work-dir <work dir> --arm native --model haiku --limit-cells 2
```

If both arms leave valid sessions (`metrics.json` says `"valid": true`), the setup works. Scores on 2 cells are meaningless: do not read anything into them. To pick other cells, pass the same `--cell <cell id>` options to `ingest.py` and `run_cell.py` (with `--instances 1`).

For the whole sample, ingest the 102 contracts over two instances (`--instances 2 --shard 1` and `--shard 2`, one run each) and pass both `--base-url` values to `run_cell.py` in shard order, without `--limit-cells`. That is 840 sessions per arm and model. The published tuned run, 2,520 sessions with four in parallel, took about 2.3 hours; `run_cell.py` runs sessions one at a time, so parallelize by starting several processes on disjoint `--cell` selections or by adapting the loop.

## Plug in another model or agent

**Another Claude model.** `--model` takes `sonnet`, `haiku`, `opus` (the study's ids) or any model id your Claude Code accepts, for example `--model claude-opus-5-5`. Everything else is unchanged.

**Another agent.** The scorer reads session folders, not agents. To score any agent, give each cell the same prompt and the same tool surface as the arm, then write one folder per cell under `<work dir>/sessions/<label>/<cell slug>/` (the slug is `test-<tag>-<first 6 hex of the SHA-1 of the category>`; `run_cell.py --dry-run` prints it) holding:

- `cell.json`: at least `qa_id`, `title`, `arm` (`cortrix` or `native`), `config`;
- `metrics.json`: `{"valid": true, ...}`; set `valid` to false for a session that broke your isolation rules;
- `answer.txt`: the agent's final answer, exactly the JSON the prompt asks for;
- for the Cortrix arm, `queries.jsonl`: the recording proxy's log of the `/api/v1/query` calls the agent made. `query_recorder.Recorder(base_url, log_path)` is a ready proxy: point the agent's Cortrix connection at the URL it returns. Without the log, passages inside one confidence level are ordered by text instead of by retrieval score, and the AUPR is not comparable with the published Cortrix arms.

Then run `python benchmarks/cuad-clause-finding/runner/postprocess.py --test-json <data dir>/test.json <session folders>` and `score.py sessions` as above. The prompts are in `prompts/`; `prompts/task-cortrix.md` is a template filled by `common.cortrix_prompt`, `prompts/task-native.md` by `common.native_prompt`. Tool surface: the Cortrix arm allows `cortrix_query`, `cortrix_list_documents`, `cortrix_document_status` and `cortrix_find_documents` and nothing else; the native arm allows Read, Grep and Glob over `contract.txt`.

## Licenses

Code under `runner/`, `tests/` and `tools/` is licensed under `Apache-2.0`. Documentation, prompts, the cell list and published results are licensed under `CC-BY-4.0`. CUAD is by The Atticus Project, licensed under CC BY 4.0, and is not distributed here except for short excerpts in the published prediction files; the official `evaluate.py` carries no license and is not distributed. See [LICENSES/README.md](../../LICENSES/README.md) and [NOTICE.md](../../NOTICE.md).
