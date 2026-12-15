"""Shared configuration and small helpers for the benchmark runner.

Every location, port and limit comes from an environment variable or a command-line flag. Defaults are relative to the
current working directory, so run the commands from one directory (see docs/reproduction.md).

  NISTA_RUN_DIR       run directory: manifest, answers, judging jobs, bundle             default ./nista-run
  NISTA_DATA_DIR      directory holding nista-2024-25.csv and nista-2025-26.csv           default ./data/nista
  PM_DATA_DIR         data directory of the application (database, spend ledger)          default ./pm-root/data
  PM_BUDGET_CAP_CNY   spend cap enforced by the model proxy ledger                        default 100
  PM_BUDGET_STOP_FRACTION  fraction of the cap at which the runner stops and reports      default 0.8
"""
from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import sys
import time
from pathlib import Path

BENCH_DIR = Path(__file__).resolve().parents[1]
APP_DIR = BENCH_DIR / "app"
YEARS = ("2024-25", "2025-26")
ARMS = ("cortrix", "native")
PASSES = (1, 2, 3)
GRADES = ("correct", "partial", "incorrect")
GROUPS = ("answerable", "missing_evidence")


def run_dir() -> Path:
    return Path(os.environ.get("NISTA_RUN_DIR", "nista-run")).resolve()


def data_dir() -> Path:
    return Path(os.environ.get("NISTA_DATA_DIR", "data/nista")).resolve()


def pm_data_dir() -> Path:
    return Path(os.environ.get("PM_DATA_DIR", "pm-root/data")).resolve()


def csv_path(year: str) -> Path:
    return data_dir() / f"nista-{year}.csv"


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def write_json(path, value) -> None:
    """Write atomically: a reader never sees a half-written file."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def read_lines(path) -> list[dict]:
    path = Path(path)
    if not path.exists():
        return []
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            rows.append(json.loads(line))
        except ValueError:
            pass
    return rows


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path) -> str:
    return sha256_bytes(Path(path).read_bytes())


def load_questions() -> list[dict]:
    return read_json(BENCH_DIR / "questions" / "questions.json")


def use_application() -> None:
    """Make the application package importable and point it at PM_DATA_DIR."""
    os.environ.setdefault("PM_DATA_DIR", str(pm_data_dir()))
    if str(APP_DIR) not in sys.path:
        sys.path.insert(0, str(APP_DIR))


def ledger_rows(ledger_path=None, run_id=None) -> list[dict]:
    path = Path(ledger_path or pm_data_dir() / "budget.sqlite")
    if not path.exists():
        return []
    with sqlite3.connect(f"file:{path}?mode=ro", uri=True) as db:
        db.row_factory = sqlite3.Row
        sql = "SELECT * FROM charges" + (" WHERE run_id=?" if run_id else "")
        return [dict(r) for r in db.execute(sql, (run_id,) if run_id else ())]


def ledger_total(rows) -> int:
    """Upper bound in micro-CNY: the settled charge, or the reservation while a request is unsettled."""
    return sum(r["charged_micros"] if r["charged_micros"] is not None else r["reserved_micros"] for r in rows)


def now() -> float:
    return time.time()
