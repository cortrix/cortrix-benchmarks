"""Verify the CUAD v1 data you downloaded and extract the test split.

This repository does not distribute CUAD. Download data.zip yourself from the pinned upstream commit (see --urls), then:

  python3 prepare_data.py --zip <path>/data.zip --out-dir <data dir>

The script checks the size and SHA-256 of data.zip and of the extracted test.json, checks that the test split holds 102
contracts with 41 questions each, and recomputes the 840-cell sample to confirm it equals cells/test840.json. It writes
<data dir>/test.json, the only upstream file the runner reads. CUAD v1 is by The Atticus Project, licensed CC BY 4.0.
Standard library only.
"""
from __future__ import annotations

import argparse
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common
import sample_cells


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--zip", help="path to the downloaded data.zip")
    ap.add_argument("--out-dir", help="where test.json is written")
    ap.add_argument("--urls", action="store_true", help="print the pinned upstream URLs and checksums, then exit")
    a = ap.parse_args(argv)
    if a.urls:
        print(f"CUAD v1, {common.CUAD_REPOSITORY}, commit {common.CUAD_COMMIT}")
        for name, url in common.UPSTREAM_URLS.items():
            print(f"  {name}: {url}")
        print(f"  data.zip: {common.DATA_ZIP_BYTES} bytes, SHA-256 {common.DATA_ZIP_SHA256}")
        print(f"  evaluate.py: {common.EVALUATE_PY_BYTES} bytes, SHA-256 {common.EVALUATE_PY_SHA256}")
        print(f"  category_descriptions.csv: {common.CATEGORY_DESCRIPTIONS_BYTES} bytes, SHA-256 {common.CATEGORY_DESCRIPTIONS_SHA256}")
        return
    if not a.zip or not a.out_dir:
        raise SystemExit("--zip and --out-dir are required (or --urls)")
    z = Path(a.zip)
    if z.stat().st_size != common.DATA_ZIP_BYTES or common.sha256_file(z) != common.DATA_ZIP_SHA256:
        raise SystemExit(f"{z} is not the pinned data.zip (expected {common.DATA_ZIP_BYTES} bytes, SHA-256 {common.DATA_ZIP_SHA256})")
    out = Path(a.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    target = out / "test.json"
    with zipfile.ZipFile(z) as zf:
        target.write_bytes(zf.read("test.json"))
    if target.stat().st_size != common.TEST_JSON_BYTES or common.sha256_file(target) != common.TEST_JSON_SHA256:
        raise SystemExit("extracted test.json does not match the pinned file")
    cells = sample_cells.check(str(target))
    print(f"ok: {target} verified; {len(cells)} sampled cells over {len({c['tag'] for c in cells})} contracts match cells/test840.json")


if __name__ == "__main__":
    main()
