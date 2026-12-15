"""validate_bundle.py and analyze.py on a synthetic bundle (random grades, no real answers)."""
import csv
import hashlib
import json
import random
import tempfile
import unittest
from pathlib import Path

from helpers import ROOT
import analyze
import fetch_nista
import validate_bundle

ARMS, PASSES = ["cortrix", "native"], [1, 2]


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def write_csv(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def make_bundle(out: Path, seed=1):
    rng = random.Random(seed)
    questions = json.loads((ROOT / "questions/questions.json").read_text())
    reason = "The answer states the disclosed value and attributes it to the right project and year."
    answers, sessions, primary, secondary, adjud, agreement = [], [], [], [], [], []
    predictions = {(a, p): [] for a in ARMS for p in PASSES}
    for arm in ARMS:
        for p in PASSES:
            for q in questions:
                qid = q["question_id"]
                grade = rng.choice(analyze.GRADES)
                j = {"arm": arm, "pass": p, "question_id": qid, "grade": grade, "reason": reason, "unsupported_claims": []}
                primary.append(j)
                sec, final, source = "", grade, "primary"
                if rng.random() < 0.3:
                    sec = rng.choice(analyze.GRADES)
                    secondary.append({**j, "grade": sec})
                    disputed = sec != grade
                    agreement.append({"key": [arm, str(p), qid], "primary_grade": grade, "secondary_grade": sec, "adjudicated": disputed})
                    if disputed:
                        final, source = sec, "adjudication"
                        adjud.append({**j, "grade": sec})
                answers.append({"arm": arm, "pass": p, "question_id": qid, "family": q["family"], "group": q["group"], "primary_grade": grade,
                                "secondary_grade": sec, "final_grade": final, "final_source": source})
                sessions.append({"arm": arm, "pass": p, "question_id": qid, "run_id": "r", "duration_ms": rng.randint(1000, 90000), "exit_code": 0,
                                 "model_requests": 3, "input_tokens": rng.randint(1000, 90000), "output_tokens": rng.randint(100, 5000),
                                 "cost_upper_micros_cny": 1000, "confirmed_overreach_assertions": 0, "literal_matches": 3, "distinct_literals": 4, "anomalies": ""})
                predictions[(arm, p)].append({"question_id": qid, "arm": arm, "pass": p, "answer": "text"})
    write_csv(out / "per-question/answers.csv", answers)
    write_csv(out / "sessions/metrics.csv", sessions)
    for name, value in (("primary", primary), ("secondary", secondary), ("adjudication", adjud)):
        (out / f"judgments/{name}.json").parent.mkdir(parents=True, exist_ok=True)
        (out / f"judgments/{name}.json").write_text(json.dumps(value))
    (out / "judgments/agreement.json").write_text(json.dumps({"rows": agreement}))
    for (arm, p), rows in predictions.items():
        (out / f"predictions/{arm}-pass{p}.json").parent.mkdir(parents=True, exist_ok=True)
        (out / f"predictions/{arm}-pass{p}.json").write_text(json.dumps(rows))
    manifest = {"bundle_id": "synthetic", "cortrix": {}, "application": {}, "harness": {}, "model": {}, "judges": {},
                "dataset": {n: {k: s[k] for k in ("url", "bytes", "sha256", "data_rows", "columns")} for n, s in fetch_nista.FILES.items()},
                "question_set": {"questions_sha256": sha(ROOT / "questions/questions.json"), "references_sha256": sha(ROOT / "references/reference-answers.json"),
                                 "judge_criteria_sha256": sha(ROOT / "references/judge-criteria.json"), "rubric_sha256": sha(ROOT / "rubric/rules.md"),
                                 "prompts_sha256": {p.name: sha(p) for p in (ROOT / "prompts").glob("*.md")}},
                "run": {"arms": ARMS, "passes": PASSES}, "judging": {}}
    (out / "manifest.json").write_text(json.dumps(manifest))
    (out / "analysis.json").write_text(json.dumps(json.loads(json.dumps(analyze.compute(out)))))
    lines = [f"{sha(f)}  {f.relative_to(out)}" for f in sorted(out.rglob("*")) if f.is_file()]
    (out / "checksums.sha256").write_text("\n".join(lines) + "\n")


class BundleTests(unittest.TestCase):
    def test_a_consistent_bundle_validates_and_a_changed_one_does_not(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "bundle"
            make_bundle(out)
            notes = validate_bundle.validate(out)
            self.assertTrue(any("analysis.json reproduced" in n for n in notes))
            result = analyze.compute(out)
            self.assertEqual(set(result["views"]), {"answerable", "missing_evidence", "all_questions"})
            self.assertEqual([result["views"][v]["questions"] for v in ("answerable", "missing_evidence", "all_questions")], [132, 18, 150])
            self.assertEqual(result["views"]["answerable"]["arms"]["cortrix"]["1"]["answers"], 132)
            (out / "per-question/answers.csv").write_text((out / "per-question/answers.csv").read_text().replace("correct", "partial", 1))
            with self.assertRaises(validate_bundle.BundleError):
                validate_bundle.validate(out)

    def test_percentile_is_nearest_rank(self):
        self.assertEqual(analyze.percentile(list(range(1, 101)), 0.95), 95)
        self.assertEqual(analyze.percentile([5], 0.95), 5)


if __name__ == "__main__":
    unittest.main()
