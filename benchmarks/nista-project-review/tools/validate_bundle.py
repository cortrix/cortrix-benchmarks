"""Validate a result bundle of the NISTA project review benchmark: structure, checksums, coverage, grades and analysis.

  python3 tools/validate_bundle.py results/published/<bundle id>

Checks: every required file exists; checksums.sha256 lists every file of the bundle except itself and every digest matches; the
manifest names the dataset, question set and rubric identities of this repository; the per-answer, session, prediction and primary
judgment files cover exactly arms x passes x 150 questions; every final grade follows from the primary and adjudicated judgments;
every judgment carries an English reason; and analysis.json equals the numbers recomputed by analyze.py. It does not run any
model and does not need the data files.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / "runner" / "data"))
import analyze  # noqa: E402
import fetch_nista  # noqa: E402

CJK = re.compile('[' + chr(0x4e00) + '-' + chr(0x9fff) + ']')
REQUIRED = ["manifest.json", "analysis.json", "checksums.sha256", "per-question/answers.csv", "sessions/metrics.csv",
            "judgments/primary.json", "judgments/secondary.json", "judgments/adjudication.json", "judgments/agreement.json"]
MANIFEST_KEYS = ("bundle_id", "cortrix", "application", "harness", "model", "judges", "dataset", "question_set", "run", "judging")


class BundleError(Exception):
    pass


def check(cond: bool, message: str) -> None:
    if not cond:
        raise BundleError(message)


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify_checksums(root: Path) -> int:
    listed = {}
    for line in (root / "checksums.sha256").read_text().splitlines():
        if line.strip():
            digest, name = line.split("  ", 1)
            listed[name] = digest
    files = sorted(str(p.relative_to(root)) for p in root.rglob("*") if p.is_file() and p.name != "checksums.sha256")
    check(sorted(listed) == files, f"checksums.sha256 and the bundle differ: {sorted(set(listed) ^ set(files))[:5]}")
    for name, digest in listed.items():
        check(sha256(root / name) == digest, f"checksum mismatch: {name}")
    return len(listed)


def read_csv(path: Path) -> list[dict]:
    with open(path, newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def validate(bundle, skip_analysis: bool = False) -> list[str]:
    root = Path(bundle)
    notes = []
    for name in REQUIRED:
        check((root / name).is_file(), f"missing {name}")
    notes.append(f"{verify_checksums(root)} files match checksums.sha256")
    manifest = json.loads((root / "manifest.json").read_text())
    for key in MANIFEST_KEYS:
        check(key in manifest, f"manifest.json lacks {key}")
    for name, spec in fetch_nista.FILES.items():
        got = manifest["dataset"][name]
        check(all(got[k] == spec[k] for k in ("url", "bytes", "sha256", "data_rows", "columns")), f"manifest dataset identity of {name} differs from runner/data/fetch_nista.py")
    qs = manifest["question_set"]
    for key, path in (("questions_sha256", "questions/questions.json"), ("references_sha256", "references/reference-answers.json"),
                      ("judge_criteria_sha256", "references/judge-criteria.json"), ("rubric_sha256", "rubric/rules.md")):
        check(qs[key] == sha256(ROOT / path), f"{path} differs from the manifest")
    for name, digest in qs["prompts_sha256"].items():
        check(digest == sha256(ROOT / "prompts" / name), f"prompts/{name} differs from the manifest")
    questions = json.loads((ROOT / "questions/questions.json").read_text())
    ids = [q["question_id"] for q in questions]
    check(len(ids) == 150 == len(set(ids)), "questions.json does not hold 150 distinct questions")
    groups = {q["question_id"]: q["group"] for q in questions}
    check(sum(g == "answerable" for g in groups.values()) == 132 and sum(g == "missing_evidence" for g in groups.values()) == 18,
          "questions.json does not define 132 answerable and 18 missing_evidence questions")
    arms, passes = manifest["run"]["arms"], manifest["run"]["passes"]
    expected = {(arm, str(p), q) for arm in arms for p in passes for q in ids}
    answers = read_csv(root / "per-question/answers.csv")
    keys = {(r["arm"], r["pass"], r["question_id"]) for r in answers}
    check(len(answers) == len(expected) and keys == expected, "per-question/answers.csv does not cover exactly arms x passes x 150 questions")
    check(all(r["group"] == groups[r["question_id"]] for r in answers), "a question group in answers.csv differs from questions.json")
    sessions = {(r["arm"], r["pass"], r["question_id"]) for r in read_csv(root / "sessions/metrics.csv")}
    check(sessions == expected, "sessions/metrics.csv does not cover exactly the answers")
    for arm in arms:
        for p in passes:
            preds = json.loads((root / f"predictions/{arm}-pass{p}.json").read_text())
            got = {(arm, str(p), x["question_id"]) for x in preds}
            want = {k for k in expected if k[0] == arm and k[1] == str(p)}
            check(got == want and len(preds) == len(want), f"predictions/{arm}-pass{p}.json covers other answers")
            check(all(x["answer"] for x in preds), f"predictions/{arm}-pass{p}.json holds an empty answer")
    primary = json.loads((root / "judgments/primary.json").read_text())
    secondary = json.loads((root / "judgments/secondary.json").read_text())
    adjud = json.loads((root / "judgments/adjudication.json").read_text())
    jkey = lambda j: (j["arm"], str(j["pass"]), j["question_id"])
    check({jkey(j) for j in primary} == expected and len(primary) == len(expected), "judgments/primary.json does not cover exactly the answers")
    check({jkey(j) for j in adjud} <= {jkey(j) for j in secondary}, "an adjudicated answer is not in the secondary sample")
    check(len(secondary) >= int(0.2 * len(expected)), "the secondary sample is smaller than 20 percent")
    pg, sg, ag = ({jkey(j): j["grade"] for j in js} for js in (primary, secondary, adjud))
    for r in answers:
        k = (r["arm"], r["pass"], r["question_id"])
        check(r["primary_grade"] == pg[k] and r["secondary_grade"] == sg.get(k, ""), f"answers.csv grades differ from judgments for {k}")
        check(r["final_grade"] == ag.get(k, pg[k]) and r["final_source"] == ("adjudication" if k in ag else "primary"), f"final grade does not follow from judgments for {k}")
    for name, items in (("primary", primary), ("secondary", secondary), ("adjudication", adjud)):
        for j in items:
            check(j["grade"] in analyze.GRADES, f"{name}: bad grade for {jkey(j)}")
            check(isinstance(j["reason"], str) and len(j["reason"]) > 20 and not CJK.search(j["reason"]), f"{name}: the reason is not an English statement for {jkey(j)}")
            for u in j["unsupported_claims"]:
                check(isinstance(u["reason"], str) and not CJK.search(u["reason"]), f"{name}: unsupported-claim reason is not English for {jkey(j)}")
    notes.append(f"{len(expected)} answers covered by answers, sessions, predictions and primary judgments; {len(secondary)} secondary and {len(adjud)} adjudicated judgments")
    if skip_analysis:
        return notes
    result = analyze.compute(root)
    check(json.loads((root / "analysis.json").read_text()) == json.loads(json.dumps(result)), "analysis.json is not reproduced by analyze.py")
    notes.append("analysis.json reproduced exactly from the per-answer files")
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
