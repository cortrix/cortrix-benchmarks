"""Validate a CUAD clause-finding result bundle: structure, checksums, cell coverage, and (with numpy) the analysis.

  python3 tools/validate_bundle.py results/published/cuad-test840-claude-2026-12-v1
  python3 tools/validate_bundle.py results/published/cuad-test840-claude-2026-12-v1 --skip-analysis

Checks: every required file exists; checksums.sha256 lists every file of the bundle except itself and every digest matches;
the manifest names the pinned upstream identities; each per-cell, session and prediction file covers exactly the 840 cells of
cells/test840.json; the official evaluate.py output recorded for each arm and model equals the numbers recomputed from the
per-cell curves; and analysis.json is reproduced exactly by analyze.py. It does not rerun any session and does not need the
CUAD data.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "runner"))
import common

ARMS = ("tuned", "native", "default")
MODELS = ("sonnet", "haiku", "opus")
REQUIRED = ["README.md", "manifest.json", "reproduction.md", "analysis.json", "official-evaluate-output.json", "checksums.sha256"]


class BundleError(Exception):
    pass


def check(cond: bool, message: str) -> None:
    if not cond:
        raise BundleError(message)


def verify_checksums(root: Path) -> int:
    listed = {}
    for line in (root / "checksums.sha256").read_text().splitlines():
        if line.strip():
            digest, name = line.split("  ", 1)
            listed[name] = digest
    files = sorted(str(p.relative_to(root)) for p in root.rglob("*") if p.is_file() and p.name != "checksums.sha256")
    check(sorted(listed) == files, f"checksums.sha256 and the bundle differ: {sorted(set(listed) ^ set(files))[:5]}")
    for name, digest in listed.items():
        check(hashlib.sha256((root / name).read_bytes()).hexdigest() == digest, f"checksum mismatch: {name}")
    return len(listed)


def validate(bundle, skip_analysis: bool = False) -> list[str]:
    root = Path(bundle)
    notes = []
    for name in REQUIRED:
        check((root / name).is_file(), f"missing {name}")
    notes.append(f"{verify_checksums(root)} files match checksums.sha256")
    manifest = json.loads((root / "manifest.json").read_text())
    for key in ("bundle_id", "scope", "upstream", "software", "runs", "arms", "models", "limitations", "not_evidence_of"):
        check(key in manifest, f"manifest.json lacks {key}")
    up = manifest["upstream"]
    check(up["cuad_commit"] == common.CUAD_COMMIT and up["data_zip_sha256"] == common.DATA_ZIP_SHA256
          and up["evaluate_py_sha256"] == common.EVALUATE_PY_SHA256, "manifest upstream identities differ from runner/common.py")
    cells = common.load_cells()
    qa_ids = [c["qa_id"] for c in cells]
    check(len(qa_ids) == 840 == len(set(qa_ids)), "cells/test840.json does not hold 840 distinct cells")
    for arm in ARMS:
        for m in MODELS:
            label = f"{arm}-{m}"
            per_cell = json.loads((root / "per-cell" / f"{label}.json").read_text())
            check(sorted(c["qa_id"] for c in per_cell["cells"]) == sorted(qa_ids), f"per-cell/{label}.json covers other cells")
            with open(root / "sessions" / f"{label}.csv", newline="") as fh:
                rows = list(csv.DictReader(fh))
            check(sorted(r["qa_id"] for r in rows) == sorted(qa_ids) and all(r["valid"] == "1" for r in rows),
                  f"sessions/{label}.csv does not hold 840 valid sessions")
            preds = json.loads((root / "predictions" / f"{label}.json").read_text())
            check(sorted(preds) == sorted(qa_ids), f"predictions/{label}.json covers other cells")
            check(all(len(p["text"]) <= 100_000 for v in preds.values() for p in v), f"predictions/{label}.json holds a huge span")
    notes.append("9 arm-model combinations cover exactly the 840 cells of cells/test840.json")
    if skip_analysis:
        return notes
    try:
        import numpy  # noqa: F401
    except ImportError:
        notes.append("numpy is not installed: analysis not recomputed")
        return notes
    import analyze
    result = analyze.compute(root)
    check(json.loads((root / "analysis.json").read_text()) == json.loads(json.dumps(result)), "analysis.json is not reproduced by analyze.py")
    official = json.loads((root / "official-evaluate-output.json").read_text())["by_arm_model"]
    for label, line in official.items():
        a = result["arms"][label]
        mine = f"AUPR: {a['AUPR']:.3f}, Precision at 80% Recall: {a['Precision at 80% Recall']:.3f}, Precision at 90% Recall: {a['Precision at 90% Recall']:.3f}"
        check(line == mine, f"{label}: official output {line!r} differs from recomputed {mine!r}")
    notes.append("analysis.json reproduced exactly; recomputed AUPR and precision-at-recall equal the recorded official output")
    return notes


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("bundle")
    ap.add_argument("--skip-analysis", action="store_true")
    a = ap.parse_args(argv)
    try:
        for note in validate(a.bundle, a.skip_analysis):
            print("ok:", note)
    except BundleError as e:
        raise SystemExit(f"INVALID: {e}")


if __name__ == "__main__":
    main()
