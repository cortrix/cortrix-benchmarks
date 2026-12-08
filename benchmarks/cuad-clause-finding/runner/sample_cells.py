"""The 840-cell test sample, and the full cell records (with prompts) built from a CUAD test.json.

The sample is fixed: each of the 41 categories gets 20 or 21 of the 102 test contracts (21 for 20 categories drawn by the
seed), and contracts are picked least-loaded first with a seeded random tie-break, so every contract holds 8 or 9 cells.
The draw never reads a gold answer. `cells/test840.json` is the published result of this draw; `check` recomputes it.

Usage:
  python3 sample_cells.py check --test-json <data dir>/test.json     recompute the draw and compare it with cells/test840.json
  python3 sample_cells.py build --test-json <data dir>/test.json --out cells-full.json [--config tuned|default]
                                                                     write every cell with its question, description and prompts
"""
from __future__ import annotations

import argparse
import collections
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common

SEED = 20261202
SIZE = 840


def contracts_from_test_json(path) -> dict:
    """title -> {"context": text, "questions": {category: (question, description)}} from CUAD's test.json."""
    out = {}
    for d in common.load_json(path)["data"]:
        paragraphs = d["paragraphs"]
        assert len(paragraphs) == 1, d["title"]
        qs = {}
        for qa in paragraphs[0]["qas"]:
            m = common.QUESTION_RE.match(qa["question"])
            assert m, qa["question"]
            qs.setdefault(m.group("cat"), (qa["question"], m.group("desc")))
        out[d["title"]] = {"context": paragraphs[0]["context"], "questions": qs}
    return out


def draw(tags: list[str], categories: list[str]) -> list[tuple[str, str]]:
    """(tag, category) of the 840 sampled cells, in draw order. Same arithmetic as the study."""
    tags, cats = sorted(tags), sorted(categories)
    rng = random.Random(SEED)
    quota = {k: (21 if i < 20 else 20) for i, k in enumerate(rng.sample(cats, len(cats)))}
    assert sum(quota.values()) == SIZE
    load, chosen = collections.Counter(), []
    for cat in rng.sample(cats, len(cats)):
        for t in sorted(tags, key=lambda t: (load[t], rng.random()))[:quota[cat]]:
            load[t] += 1
            chosen.append((t, cat))
    assert len(chosen) == SIZE and len(set(chosen)) == SIZE
    return chosen


def sample(contracts: dict) -> list[dict]:
    """The sampled cells, sorted by qa_id, from the parsed contracts. Every contract must carry all 41 categories."""
    by_tag = {common.tag_for(t): t for t in contracts}
    assert len(by_tag) == len(contracts) == 102, len(contracts)
    cats = sorted(contracts[next(iter(contracts))]["questions"])
    assert len(cats) == 41 and all(sorted(c["questions"]) == cats for c in contracts.values())
    cells = []
    for tag, cat in draw(list(by_tag), cats):
        title = by_tag[tag]
        question, description = contracts[title]["questions"][cat]
        cells.append({"title": title, "category": cat, "qa_id": f"{title}__{cat}", "tag": tag,
                      "contract_chars": len(contracts[title]["context"]), "question": question, "description": description})
    return sorted(cells, key=lambda c: c["qa_id"])


PUBLISHED_KEYS = ("title", "category", "qa_id", "tag", "contract_chars")


def check(test_json: str) -> list[dict]:
    cells = sample(contracts_from_test_json(test_json))
    published = common.load_cells()
    mine = [{k: c[k] for k in PUBLISHED_KEYS} for c in cells]
    if mine != published:
        diff = [i for i, (a, b) in enumerate(zip(mine, published)) if a != b][:3]
        raise SystemExit(f"recomputed sample differs from cells/test840.json (len {len(mine)} vs {len(published)}, first diffs {diff})")
    return cells


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=["check", "build"])
    ap.add_argument("--test-json", required=True)
    ap.add_argument("--out")
    ap.add_argument("--config", choices=common.CONFIGS, default="tuned")
    a = ap.parse_args(argv)
    cells = check(a.test_json)
    if a.command == "check":
        print(f"ok: {len(cells)} cells over {len({c['tag'] for c in cells})} contracts match cells/test840.json")
        return
    if not a.out:
        raise SystemExit("--out is required for build")
    out = []
    for c in cells:
        prompt, call = common.cortrix_prompt(c, a.config)
        out.append({**c, "first_call": call, "cortrix_prompt": prompt, "native_prompt": common.native_prompt(c)})
    common.save_json(a.out, {"config": a.config, "cells": out})
    print(f"wrote {len(out)} cells to {a.out}")


if __name__ == "__main__":
    main()
