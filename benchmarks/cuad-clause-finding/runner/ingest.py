"""Ingest the 102 CUAD test contracts into a Cortrix server, one namespace per contract.

Each contract is uploaded as inline text through POST /api/v1/documents into a namespace named after its tag
(`cuad-<first 12 hex of the SHA-1 of the title>`), with metadata {"tags": [tag], "cuad_title": title, "cuad_split": "test"}.
The run waits for every ingest task to reach a terminal state and then checks that each namespace holds exactly one document.

A Cortrix server instance holds at most 64 namespaces by default (`max_namespaces_per_instance`), so 102 contracts need at
least two instances. The sorted tags are cut into consecutive slices, one slice per instance:

  python3 ingest.py --test-json <data dir>/test.json --out-dir <work dir>/ingest --base-url http://127.0.0.1:8080 --instances 2 --shard 1
  python3 ingest.py --test-json <data dir>/test.json --out-dir <work dir>/ingest --base-url http://127.0.0.1:8081 --instances 2 --shard 2

Run one command per instance. run_cell.py takes the same instance list (--base-url repeated, in shard order) and sends each
cell to the instance that holds its contract. Standard library only.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common


def call(base, method, path, body=None, timeout=60, api_key=None):
    data = json.dumps(body).encode() if body is not None else None
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    req = urllib.request.Request(base + path, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read()
            return r.status, (json.loads(raw) if raw else None)
    except urllib.error.HTTPError as e:
        raw = e.read()
        try:
            return e.code, json.loads(raw)
        except ValueError:
            return e.code, {"raw": raw.decode(errors="replace")}


def unwrap(body):
    return body.get("data", body) if isinstance(body, dict) else body


def contracts(test_json) -> dict:
    out = {}
    for d in common.load_json(test_json)["data"]:
        ctx = {p["context"] for p in d["paragraphs"]}
        assert len(ctx) == 1, d["title"]
        out[d["title"]] = ctx.pop()
    return out


def select_tags(limit_cells: int | None = None, cell_ids: list[str] | None = None) -> list[str]:
    """Sorted tags of the contracts in play. Without `limit_cells` and `cell_ids`, all contracts of the published cells.
    With `limit_cells`, the contracts of the first N cells; with `cell_ids`, the contracts of those cells (qa_id form of
    run_cell.py --cell). With both, the union."""
    if not limit_cells and not cell_ids:
        return sorted({c["tag"] for c in common.load_cells()})
    tags = {c["tag"] for c in common.load_cells(limit_cells)} if limit_cells else set()
    if cell_ids:
        by_id = {c["qa_id"]: c["tag"] for c in common.load_cells()}
        missing = sorted(set(cell_ids) - set(by_id))
        if missing:
            raise SystemExit(f"unknown cell(s): {missing}")
        tags |= {by_id[i] for i in cell_ids}
    return sorted(tags)


def plan_for_shard(test_json, instances: int, shard: int, limit_cells: int | None = None,
                   cell_ids: list[str] | None = None) -> list[tuple[str, str, str]]:
    """[(tag, title, text)] of the contracts on instance `shard` (1-based) of `instances`, in tag order. With `limit_cells`
    only the contracts of the first N published cells are in play; with `cell_ids` only those of the named cells."""
    texts = contracts(test_json)
    tagged = {common.tag_for(t): t for t in texts}
    assert len(tagged) == len(texts)
    tags = select_tags(limit_cells, cell_ids)
    assert all(t in tagged for t in tags), "cells/test840.json names a contract that is not in this test.json"
    size = common.shard_count(len(tags), instances)
    assert size <= common.MAX_NAMESPACES_PER_INSTANCE, (
        f"{size} namespaces per instance exceeds the default limit of {common.MAX_NAMESPACES_PER_INSTANCE}; use more --instances")
    keep = tags[(shard - 1) * size: shard * size]
    return [(t, tagged[t], texts[tagged[t]]) for t in keep]


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--test-json", required=True)
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--base-url", default="http://127.0.0.1:8080")
    ap.add_argument("--instances", type=int, default=2, help="number of Cortrix instances the contracts are spread over")
    ap.add_argument("--shard", type=int, default=1, help="1-based slice held by --base-url")
    ap.add_argument("--api-key", default=os.environ.get("CORTRIX_API_KEY"), help="bearer token, if the server needs one")
    ap.add_argument("--limit-cells", type=int, help="bounded rerun: only the contracts of the first N cells of cells/test840.json")
    ap.add_argument("--cell", action="append", help="qa_id of one cell, as in run_cell.py --cell (repeatable): ingest the "
                    "contract of that cell; combines with --limit-cells as a union")
    ap.add_argument("--dry-run", action="store_true", help="print the slice and exit without contacting the server")
    a = ap.parse_args(argv)
    assert 1 <= a.shard <= a.instances
    base = a.base_url.rstrip("/") + "/api/v1"
    plan = plan_for_shard(a.test_json, a.instances, a.shard, a.limit_cells, a.cell)
    if a.dry_run:
        print(json.dumps({"base_url": a.base_url, "shard": f"{a.shard}/{a.instances}", "contracts": len(plan),
                          "first_tag": plan[0][0], "last_tag": plan[-1][0]}))
        return
    out = Path(a.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    manifest = [{"tag": tag, "title": title, "chars": len(text)} for tag, title, text in plan]
    (out / f"manifest-{a.shard}of{a.instances}.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False))

    log = []
    for tag, title, text in plan:
        st, body = call(base, "POST", "/namespaces", {"name": tag}, api_key=a.api_key)
        if st not in (200, 201, 409):
            raise SystemExit(f"namespace create failed for {tag}: HTTP {st} {json.dumps(body)[:300]} "
                             f"(an instance holds at most {common.MAX_NAMESPACES_PER_INSTANCE} namespaces by default)")
        doc = {"namespace": tag, "content": text, "filename": title + ".txt",
               "metadata": {"tags": [tag], "cuad_title": title, "cuad_split": "test"}}
        for attempt in range(5):
            st, resp = call(base, "POST", "/documents", doc, api_key=a.api_key)
            if st != 429:
                break
            time.sleep(5 * (attempt + 1))
        task = unwrap(resp) or {}
        log.append({"title": title, "tag": tag, "namespace": tag, "http": st, "task_id": task.get("task_id")})
        print(st, tag, title[:60], flush=True)
        time.sleep(1.1)  # stay under 60 requests per minute

    pending = {e["task_id"]: e for e in log if e["task_id"]}
    while pending:
        for tid, e in list(pending.items()):
            st, resp = call(base, "GET", f"/documents/tasks/{tid}/progress", api_key=a.api_key)
            task = unwrap(resp) or {}
            status = task.get("status")
            if status in ("completed", "failed", "cancelled"):
                e.update(status=status, document_id=task.get("document_id"), detail=None if status == "completed" else resp)
                del pending[tid]
        print(f"pending {len(pending)}", flush=True)
        if pending:
            time.sleep(15)
    bad = [e for e in log if e.get("status") != "completed"]
    for e in log:  # each contract lives alone in its namespace
        st, resp = call(base, "GET", f"/namespaces/{e['namespace']}", api_key=a.api_key)
        count = (unwrap(resp) or {}).get("doc_count")
        e["doc_count"] = count
        if count != 1 and e not in bad:
            bad.append(e)
    (out / f"ingest-{a.shard}of{a.instances}.json").write_text(json.dumps(log, indent=2, ensure_ascii=False))
    print(f"done: {len(log) - len(bad)} contracts ready, {len(bad)} not")
    raise SystemExit(1 if bad else 0)


if __name__ == "__main__":
    main()
