# Reproduction from a clean machine

This procedure runs the whole benchmark: download and verify the data, install and start Cortrix, start the application, answer 150 questions with both arms in three passes, grade every answer with model judges and assemble a validated result bundle. The answering step costs model usage (see "Spend" below); everything before it, and everything in step 0, costs nothing.

All commands run from one working directory (call it `work/`) that holds a clone of this repository (`cortrix-benchmarks/`) and the run directories (`data/`, `pm-root/`, `nista-run/`). Every location, port and limit can be overridden with the environment variables listed in `app/.env.example` and in the header of `runner/common.py`. The commands below use this shorthand:

```bash
export BENCH="$PWD/cortrix-benchmarks/benchmarks/nista-project-review"
```

## 0. Check the repository without a model

```bash
python3 -m unittest discover -s "$BENCH/tests"
```

For the application's own tests, create the Python 3.12 environment of step 3 first and run `PM_DATA_DIR=$(mktemp -d) python -m unittest discover -s tests` from `app/`.

## 1. Data

```bash
python3 "$BENCH/runner/data/fetch_nista.py" --out-dir data/nista
```

Downloads the two NISTA CSV files and verifies the byte count, SHA-256, row count and column count. Add `--verify-only` to check files that are already in place. The files are not committed to this repository.

## 2. Cortrix server

Install Cortrix from the Docker quick start of the public repository, at the commit you want to measure:

```bash
git clone https://github.com/cortrix/cortrix.git && git -C cortrix checkout <commit>
export CORTRIX_REPO_DIR="$PWD/cortrix"
"$BENCH/app/deploy/start-core.sh"
```

The script starts the stack of `deploy/docker-compose.yml` with one override file (the two retrieval candidate limits the application expects) and waits until the API, the embedding model and the reranker are ready. The API listens on `127.0.0.1:19460`; set `CORTRIX_HTTP_PORT` to use another port (and `PM_CORE_URL` to match). The first start builds the image and downloads about 1.2 GB of model files.

On a host that cannot reach GitHub or Hugging Face directly, two things need help. The image build fetches C++ dependencies from GitHub: build it once with your proxy as build arguments (`docker compose -p pm-review-core -f "$CORTRIX_REPO_DIR/deploy/docker-compose.yml" -f "$BENCH/app/deploy/docker-compose.override.yml" build --build-arg HTTPS_PROXY=<proxy> --build-arg HTTP_PROXY=<proxy>`), and `start-core.sh` reuses the cached build. The first start downloads the pinned model files from Hugging Face into the `models/` directory of the data volume: you can copy them from another Cortrix data volume with the same `deploy/model-manifest.tsv` instead, because the server verifies every file's size and SHA-256 against that manifest before it starts.

## 3. Application

The Harness plugin build needs Node.js 22.21.1 or later. If the machine has none, unpack the official binary next to the run directories and verify it against the published checksums:

```bash
curl -fsSLO https://nodejs.org/dist/v22.21.1/node-v22.21.1-linux-x64.tar.xz
curl -fsSL https://nodejs.org/dist/v22.21.1/SHASUMS256.txt | grep ' node-v22.21.1-linux-x64.tar.xz$' | sha256sum -c -
tar -xJf node-v22.21.1-linux-x64.tar.xz && export PATH="$PWD/node-v22.21.1-linux-x64/bin:$PATH"
```

The Harness installs the plugin's packages with pnpm; install pnpm 10.20.0 the same way if it is missing:

```bash
npm install --prefix "$PWD/pnpm-10.20.0" pnpm@10.20.0 && export PATH="$PWD/pnpm-10.20.0/node_modules/.bin:$PATH"
```

The application's locked dependencies include DeepSeek Harness (`deepseek-harness-sdk` and `deepseek-harness-runtime-bin`, 0.2.1rc2), so the `dsh` command is in the virtual environment once they are installed:

```bash
python3.12 -m venv .venv && source .venv/bin/activate
python -m pip install -r "$BENCH/app/requirements.lock.txt"
export PM_ROOT="$PWD/pm-root" PM_DATA_DIR="$PWD/pm-root/data" PYTHONPATH="$BENCH/app"
export PM_BUDGET_CAP_CNY=100          # spend cap of the model proxy ledger; the runner stops at 80 percent of it
DSH_BIN="$(command -v dsh)" "$BENCH/app/deploy/build-plugin.sh"
python -m pm_mvp prepare --source data/nista/nista-2024-25.csv --report-year 2024-25
python -m pm_mvp prepare --source data/nista/nista-2025-26.csv --report-year 2025-26
python -m pm_mvp ingest --limit 3     # a three-document trial, then:
python -m pm_mvp ingest --all         # all 402 snapshots into Cortrix
```

`prepare` accepts only files whose SHA-256 matches the approved identities. Ingestion creates one namespace per snapshot in the Cortrix server; check `python -m pm_mvp doctor` after step 4.

## 4. Model proxy and application service

The model proxy is the only process that holds the provider key. Start it and the service in two terminals with the same `PM_DATA_DIR`:

```bash
DEEPSEEK_API_KEY=... python -m pm_mvp proxy        # 127.0.0.1:8847, or PM_PROXY_PORT
python -m pm_mvp serve                              # 127.0.0.1:8846, or PM_APP_PORT
```

Ports are configurable. If you change them, set `PM_APP_URL`, `PM_PROXY_URL` (and `PM_CORE_URL`) to the matching URLs in every shell that starts or uses these processes: the Harness plugin and the worker read them. `python -m pm_mvp doctor` should report `ready: true`; it makes no model call. The workbench token is written to `$PM_DATA_DIR/access-token` on the first start of the service.

## 5. Native arm

```bash
export NISTA_RUN_DIR="$PWD/nista-run" NISTA_DATA_DIR="$PWD/data/nista"
python3 "$BENCH/runner/native/prepare_native.py"      # control files, sandbox helper, container image, CSV copies
DEEPSEEK_API_KEY=... python3 "$BENCH/runner/native/provider_relay.py" "$NISTA_RUN_DIR/native/private/provider.sock"   # keep running
python3 "$BENCH/runner/native/probe_isolation.py"     # checks isolation with scripted tool calls; no model call
```

The relay holds the provider key; the containers never see it. The probe starts a container in probe mode and asserts that the native tools can read the CSV files but cannot reach the network or anything outside the workspace. It needs a linux-x64 Docker host.

## 6. Answer the questions

```bash
python3 "$BENCH/runner/manifest.py" write                    # records Cortrix commit, image ids, versions, hashes
python3 "$BENCH/runner/answering/run_answers.py" --passes 1 --limit 3     # a three-question trial
python3 "$BENCH/runner/answering/run_answers.py" --resume                 # all passes; --resume continues after a stop
```

Both arms run sequentially, alternating which arm goes first (see `docs/methodology.md`). The runner stops and writes `answers/stop-report.json` when the ledger reaches the stop threshold, a charge cannot be settled, or a provider failure or refusal is observed. The three-question trial also uses model calls. Its answers are the first three answers of pass 1, produced exactly like all others, so the full run with `--resume` keeps them and does not ask the questions again.

### Spend

The answering calls of one full run (150 questions x 2 arms x 3 passes) cost on the order of tens of CNY at list price, depending on how long the native sessions run; the list-price upper bound is written to the stop report and to every packet. Set `PM_BUDGET_CAP_CNY` above what you are willing to spend: the proxy refuses requests beyond the cap and the runner stops at `PM_BUDGET_STOP_FRACTION` (default 0.8) of it.

## 7. Grade the answers

```bash
python3 "$BENCH/runner/grading/prepare_jobs.py" primary && python3 "$BENCH/runner/grading/run_judges.py" primary
python3 "$BENCH/runner/grading/prepare_jobs.py" secondary && python3 "$BENCH/runner/grading/run_judges.py" secondary
python3 "$BENCH/runner/grading/prepare_jobs.py" adjudication && python3 "$BENCH/runner/grading/run_judges.py" adjudication
```

Each job is one fresh Codex CLI session (GPT-6.1 Sol, high effort, network and web disabled) in its own directory. `run_judges.py` validates each result and keeps a receipt (Codex version, command, problems). A failed job is kept and not retried automatically. Judging uses your Codex account; it is not metered by the ledger. Use `--dry-run` to print the commands.

## 8. Assemble and validate the bundle

```bash
python3 "$BENCH/runner/grading/assemble_bundle.py" --bundle-id <id>
python3 "$BENCH/tools/validate_bundle.py" nista-run/bundle/<id>
python3 "$BENCH/tools/analyze.py" --bundle nista-run/bundle/<id> --check
```

`validate_bundle.py` checks the files, checksums, coverage, grade derivation and `analysis.json`; `analyze.py` recomputes every number a README may quote. A bundle that passes can be reviewed and copied to `results/published/<id>/`; write its README from `analysis.json`, quoting the `answerable` group as the headline and the `missing_evidence` group next to it.
