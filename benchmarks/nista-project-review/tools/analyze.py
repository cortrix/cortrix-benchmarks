"""Recompute every number a result README may quote from the per-answer, session and judgment files of a bundle.

  python3 tools/analyze.py --bundle <bundle directory>            # print the numbers
  python3 tools/analyze.py --bundle <bundle directory> --check    # must equal analysis.json in the bundle

Standard library only. Three views are computed, defined before any run (see docs/methodology.md):
  answerable         the 132 questions that the files can answer (the headline view)
  missing_evidence   the 18 questions whose answer is not in the files; the correct behavior is to say so (always reported next to the headline)
  all_questions      both together
For each view and arm: per pass the grades, model requests, tokens, list-price cost upper bound, wall-clock P50 and P95 (nearest
rank), confirmed overreach assertions and literal matches; the mean, minimum and maximum of correct over the passes; the grades by
question family; and the agreement of the second judge with the primary judge on the sampled answers.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import statistics
from collections import Counter
from pathlib import Path

GRADES = ("correct", "partial", "incorrect")
VIEWS = (("answerable", lambda r: r["group"] == "answerable"),
         ("missing_evidence", lambda r: r["group"] == "missing_evidence"),
         ("all_questions", lambda r: True))


def read_csv(path: Path) -> list[dict]:
    with open(path, newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def percentile(values: list[float], q: float) -> float:
    """Nearest-rank percentile: the ceil(q*n)-th smallest value."""
    ordered = sorted(values)
    return ordered[math.ceil(q * len(ordered)) - 1]


def summarize(rows: list[dict]) -> dict:
    """rows: joined answer and session rows of one arm and one pass."""
    if not rows:
        return {"answers": 0}
    seconds = [int(r["duration_ms"]) / 1000 for r in rows]
    grades = Counter(r["final_grade"] for r in rows)
    return {
        "answers": len(rows),
        "correct": grades["correct"], "partial": grades["partial"], "incorrect": grades["incorrect"],
        "model_requests": sum(int(r["model_requests"]) for r in rows),
        "input_tokens": sum(int(r["input_tokens"]) for r in rows),
        "output_tokens": sum(int(r["output_tokens"]) for r in rows),
        "cost_upper_bound_cny_micros": sum(int(r["cost_upper_micros_cny"]) for r in rows),
        "p50_seconds": statistics.median(seconds),
        "p95_seconds": percentile(seconds, 0.95),
        "confirmed_overreach_assertions": sum(int(r["confirmed_overreach_assertions"]) for r in rows),
        "literal_matches": sum(int(r["literal_matches"]) for r in rows),
        "distinct_literals": sum(int(r["distinct_literals"]) for r in rows),
    }


def agreement_stats(rows: list[dict]) -> dict:
    n = len(rows)
    if not n:
        return {"sampled": 0}
    agree = sum(r["primary_grade"] == r["secondary_grade"] for r in rows)
    pc = Counter(r["primary_grade"] for r in rows)
    sc = Counter(r["secondary_grade"] for r in rows)
    pe = sum(pc[g] / n * sc[g] / n for g in GRADES)
    return {
        "sampled": n,
        "grade_matches": agree,
        "three_grade_agreement": agree / n,
        "cohens_kappa": (agree / n - pe) / (1 - pe) if pe < 1 else None,
        "correct_binary_matches": sum((r["primary_grade"] == "correct") == (r["secondary_grade"] == "correct") for r in rows),
        "adjudicated": sum(bool(r["adjudicated"]) for r in rows),
    }


def compute(bundle) -> dict:
    root = Path(bundle)
    manifest = json.loads((root / "manifest.json").read_text())
    arms, passes = manifest["run"]["arms"], manifest["run"]["passes"]
    answers = read_csv(root / "per-question" / "answers.csv")
    sessions = {(r["arm"], r["pass"], r["question_id"]): r for r in read_csv(root / "sessions" / "metrics.csv")}
    joined = [{**sessions[(a["arm"], a["pass"], a["question_id"])], **a} for a in answers]
    assert len(joined) == len(answers) == len(sessions)
    agreement = json.loads((root / "judgments" / "agreement.json").read_text())["rows"]
    group_of = {r["question_id"]: r["group"] for r in answers}
    out: dict = {"views": {}}
    for name, member in VIEWS:
        rows = [r for r in joined if member(r)]
        ids = {r["question_id"] for r in rows}
        view: dict = {"questions": len(ids), "arms": {}, "families": {}}
        for arm in arms:
            per_pass = {str(p): summarize([r for r in rows if r["arm"] == arm and r["pass"] == str(p)]) for p in passes}
            correct = [per_pass[str(p)].get("correct", 0) for p in passes]
            per_pass["correct_mean"] = sum(correct) / len(correct)
            per_pass["correct_min"] = min(correct)
            per_pass["correct_max"] = max(correct)
            view["arms"][arm] = per_pass
        for family in sorted({r["family"] for r in rows}):
            view["families"][family] = {arm: {str(p): dict(Counter(r["final_grade"] for r in rows if r["arm"] == arm and r["pass"] == str(p) and r["family"] == family))
                                              for p in passes} for arm in arms}
        view["judge_agreement"] = agreement_stats([r for r in agreement if r["key"][2] in ids])
        out["views"][name] = view
    out["judge_agreement_all_sampled"] = agreement_stats(agreement)
    return out


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--bundle", required=True)
    ap.add_argument("--check", action="store_true", help="require the result to equal analysis.json in the bundle")
    a = ap.parse_args(argv)
    result = compute(a.bundle)
    if a.check:
        recorded = json.loads((Path(a.bundle) / "analysis.json").read_text())
        if recorded != json.loads(json.dumps(result)):
            raise SystemExit("analysis.json differs from the recomputed result")
        print("ok: analysis.json equals the recomputed result")
    else:
        print(json.dumps(result, indent=1))


if __name__ == "__main__":
    main()
