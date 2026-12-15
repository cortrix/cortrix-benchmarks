# Application

The complete application of the "Cortrix application" arm: a Python 3.12 FastAPI service (`pm_mvp/`), a web workbench (`static/`), a model proxy with a spend ledger, a tool gateway, a DeepSeek Harness plugin with four read-only tools (`dsh/`), database migrations (`migrations/`), deployment scripts (`deploy/`) and the unit tests that run without a model, a service or the data (`tests/`). It is part of the benchmark and public.

## Language

The workbench interface, the error texts shown to users, the fixed review-draft wording and some model-facing rules are in Chinese, because the application writes Chinese review drafts. They are kept as they are. `pm_mvp/translations.json` holds the fixed Chinese translations of source paragraphs shown in the workbench; `pm_mvp/translation-reviews.json` records which translation sets were reviewed. See `../prompts/answer-side.md` for English versions of the model-facing rule lines.

## Configuration

Every location, port and limit is an environment variable (see `.env.example` and `pm_mvp/settings.py`):

| Variable | Meaning | Default |
|---|---|---|
| `PM_DATA_DIR` | data directory: database, spend ledger, evidence files, tokens | `./pm-data` |
| `PM_CORE_URL` | Cortrix server | `http://127.0.0.1:19460` |
| `PM_APP_URL`, `PM_APP_PORT` | the application service, as the Harness plugin reaches it, and its port | `http://127.0.0.1:8846`, `8846` |
| `PM_PROXY_URL`, `PM_PROXY_PORT` | the model proxy and its port | `http://127.0.0.1:8847`, `8847` |
| `PM_BUDGET_CAP_CNY` | spend cap of the proxy ledger | `100` |
| `PM_BUDGET_STOP_FRACTION` | fraction of the cap at which the benchmark runner stops and reports | `0.8` |
| `DEEPSEEK_API_KEY` | the model provider key; set it only for the proxy process | none |

All services listen on loopback only.

## Run

Install the locked dependencies (`requirements.lock.txt`; `requirements-tests.lock.txt` adds the test-only packages), make `pm_mvp` importable (run from this directory or set `PYTHONPATH`), then:

```bash
export PM_DATA_DIR="$PWD/../../../../pm-root/data"          # any directory
deploy/build-plugin.sh                                      # builds the Harness plugin (needs Node.js 22.21.1 or later and the dsh command)
python -m pm_mvp prepare --source <path>/nista-2024-25.csv --report-year 2024-25
python -m pm_mvp prepare --source <path>/nista-2025-26.csv --report-year 2025-26
CORTRIX_REPO_DIR=<cortrix checkout> deploy/start-core.sh   # Cortrix server from the Docker quick start
python -m pm_mvp ingest --limit 3                           # a three-document trial, then
python -m pm_mvp ingest --all                               # all 402 snapshots
DEEPSEEK_API_KEY=... python -m pm_mvp proxy                 # the only process that holds the key
python -m pm_mvp serve                                      # the application and workbench
python -m pm_mvp doctor                                     # health check, no model call
```

`prepare` accepts only files whose SHA-256 matches the official identities. The workbench asks for the token in `$PM_DATA_DIR/access-token`, created on the first `serve`. Tests (Python 3.12, dependencies from both lock files installed): `PM_DATA_DIR=$(mktemp -d) python -m unittest discover -s tests -v`.
