"""Download and verify the two NISTA annual report CSV files used by the benchmark.

  python3 runner/data/fetch_nista.py --out-dir data/nista                 # download, then verify
  python3 runner/data/fetch_nista.py --out-dir data/nista --verify-only   # verify files already in place

The files are not stored in this repository. The script writes them unchanged under the file names the benchmark expects
(nista-2024-25.csv and nista-2025-26.csv), and refuses to continue when the byte count, SHA-256, row count or column count differs
from the values recorded here and in the result bundle manifest. Source: NISTA Major Projects Annual Report data on GOV.UK,
published under the Open Government Licence v3.0.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import sys
import urllib.request
from pathlib import Path

FILES = {
    "nista-2024-25.csv": {
        "url": "https://assets.publishing.service.gov.uk/media/6895fbb63080e72710b2e2ef/nista_annual_report_data_2425.csv",
        "bytes": 629559,
        "sha256": "cac14ed4e6a90a81486bdc24295ea40996e7fd6fcd3834e3ffad8a2685f8c8b3",
        "data_rows": 213,
        "columns": 21,
    },
    "nista-2025-26.csv": {
        "url": "https://assets.publishing.service.gov.uk/media/6a4fb28da6586e258d371bfd/NISTA_Major_Projects_Annual_Report_2025-2026_Data.csv",
        "bytes": 521941,
        "sha256": "434e3667308157be0539f4ce85f208e7b69af373a2638df457f40c1197d8524e",
        "data_rows": 189,
        "columns": 21,
    },
}


class VerificationError(Exception):
    pass


def verify_bytes(name: str, data: bytes) -> list[str]:
    """Return the list of differences between data and the recorded identity of file name (empty when identical)."""
    spec = FILES[name]
    problems = []
    if len(data) != spec["bytes"]:
        problems.append(f"{name}: {len(data)} bytes, expected {spec['bytes']}")
    digest = hashlib.sha256(data).hexdigest()
    if digest != spec["sha256"]:
        problems.append(f"{name}: SHA-256 {digest}, expected {spec['sha256']}")
    try:
        rows = list(csv.reader(io.StringIO(data.decode("utf-8-sig"), newline="")))
    except UnicodeDecodeError:
        return problems + [f"{name}: not valid UTF-8"]
    if len(rows) - 1 != spec["data_rows"]:
        problems.append(f"{name}: {len(rows) - 1} data rows, expected {spec['data_rows']}")
    if rows and len(rows[0]) != spec["columns"]:
        problems.append(f"{name}: {len(rows[0])} columns, expected {spec['columns']}")
    return problems


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out-dir", required=True, type=Path)
    ap.add_argument("--verify-only", action="store_true")
    a = ap.parse_args(argv)
    a.out_dir.mkdir(parents=True, exist_ok=True)
    failed = False
    for name, spec in FILES.items():
        path = a.out_dir / name
        if not a.verify_only and not path.exists():
            request = urllib.request.Request(spec["url"], headers={"User-Agent": "nista-project-review-fetch"})
            with urllib.request.urlopen(request, timeout=120) as response:
                path.write_bytes(response.read())
        if not path.exists():
            print(f"missing: {path}", file=sys.stderr)
            failed = True
            continue
        problems = verify_bytes(name, path.read_bytes())
        for problem in problems:
            print("MISMATCH:", problem, file=sys.stderr)
        if not problems:
            print(f"ok: {name} {spec['bytes']} bytes, {spec['data_rows']} data rows, SHA-256 {spec['sha256']}")
        failed = failed or bool(problems)
    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
