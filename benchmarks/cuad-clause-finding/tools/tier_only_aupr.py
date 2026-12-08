"""AUPR when every prediction keeps only its confidence tier (no within-tier ordering).

An agent reports each passage with a 1-5 confidence level. The benchmark maps a level to a base probability and then
orders passages inside a level by the passage's retrieval score (a small offset of at most 0.04, see
docs/methodology.md). The native arm has no retrieval score, so inside a level it can only be ordered by question id
and text, which says nothing about whether a span is right. This tool snaps every probability back to the base value of
its level, so all passages of one level tie, and recomputes AUPR with cuad_metrics.py. It shows how much of each AUPR
comes from the within-tier order.

  python3 tools/tier_only_aupr.py --test-json <data>/test.json --bundle results/published/cuad-test840-claude-2026-12-v1

Needs numpy and the CUAD test.json from prepare_data.py. The official script is not needed.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "runner"))
import numpy as np

import common
import cuad_metrics

ARMS = ("tuned", "native", "default")
MODELS = ("sonnet", "haiku", "opus")


def snap(probability: float) -> float:
    """The base probability of the level this probability belongs to."""
    return min(common.LEVEL_PROB.values(), key=lambda base: abs(base - probability))


def tier_only_aupr(nbest: dict, gold: dict) -> float:
    snapped = {k: [{"text": p["text"], "probability": snap(p["probability"])} for p in v] for k, v in nbest.items()}
    counts = cuad_metrics.curve_counts(gold, snapped)
    return cuad_metrics.aupr(np.array([counts[k] for k in sorted(counts)], dtype=float).sum(0))


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--test-json", required=True)
    ap.add_argument("--bundle", required=True)
    a = ap.parse_args(argv)
    answers = {}
    for d in common.load_json(a.test_json)["data"]:
        for qa in d["paragraphs"][0]["qas"]:
            answers[qa["id"]] = [x["text"] for x in qa["answers"]]
    out = {}
    for arm in ARMS:
        for m in MODELS:
            nbest = json.loads((Path(a.bundle) / "predictions" / f"{arm}-{m}.json").read_text())
            gold = {k: answers[k] for k in nbest}
            counts = cuad_metrics.curve_counts(gold, nbest)
            current = cuad_metrics.aupr(np.array([counts[k] for k in sorted(counts)], dtype=float).sum(0))
            out[f"{arm}-{m}"] = {"aupr_with_within_tier_order": round(current, 3), "aupr_tier_only": round(tier_only_aupr(nbest, gold), 3)}
            print(f"{arm}-{m}: {out[f'{arm}-{m}']}", flush=True)
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
