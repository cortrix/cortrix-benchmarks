"""Judge jobs, judgment validation, comparison and final grades, on synthetic answers. No model, no data."""
import json
import os
import tempfile
import unittest
from pathlib import Path

from helpers import ROOT
import common
import judging


def judgment(anon, qid, grade="correct", **extra):
    base = {"answer_id": anon, "question_id": qid, "grade": grade,
            "reason": "The answer states the disclosed value and attributes it to the right project and year.",
            "matched_point_indices": [], "missing_point_indices": [], "coverage_evidence": [], "unsupported_claims": [],
            "evidence_refs": [], "source_ambiguity_flag": False}
    base.update(extra)
    return base


class JobTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        (base / "run").mkdir()
        (base / "data").mkdir()
        for year in common.YEARS:
            (base / "data" / f"nista-{year}.csv").write_text("a,b\n1,2\n")
        (base / "run" / "manifest.json").write_text('{"seed": 1}')
        self.saved = {k: os.environ.get(k) for k in ("NISTA_RUN_DIR", "NISTA_DATA_DIR")}
        os.environ["NISTA_RUN_DIR"] = str(base / "run")
        os.environ["NISTA_DATA_DIR"] = str(base / "data")
        self.questions = {q["question_id"]: q for q in common.load_questions()}
        self.criteria = common.read_json(ROOT / "references/judge-criteria.json")
        self.template = (ROOT / "prompts/judge-primary.md").read_text()

    def tearDown(self):
        for key, value in self.saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        self.tmp.cleanup()

    def make_job(self, keys, name="job"):
        job = Path(self.tmp.name) / name
        items = [(k, f"answer text of {k[2]} {k[0]}") for k in keys]
        private = judging.build_job(job, "primary", "group-01", items, self.questions, self.criteria, self.template)
        return job, private

    def test_job_holds_no_arm_or_pass(self):
        job, private = self.make_job([("cortrix", 1, "D04"), ("native", 2, "E001")])
        dumped = "".join(p.read_text() for p in job.rglob("*") if p.is_file() and p.suffix in (".json", ".md"))
        self.assertNotIn("cortrix", dumped.replace("Cortrix", ""))
        self.assertEqual(private["B0001"], {"arm": "cortrix", "pass": 1, "question_id": "D04"})
        self.assertIn("2 anonymous answers", (job / "task.md").read_text())
        self.assertNotIn("{N}", (job / "task.md").read_text())

    def test_valid_judgments_pass_and_changes_are_caught(self):
        job, _ = self.make_job([("cortrix", 1, "D04"), ("native", 1, "D04")])
        points = len(self.criteria["D04"].get("scoring_points") or [])
        good = [judgment("B0001", "D04"), judgment("B0002", "D04", "incorrect", unsupported_claims=[
            {"text_exact": "answer text", "category": "factual_error", "reason": "The value is not in the files.", "evidence_refs": []}])]
        self.assertEqual(judging.validate_judgments(job, good), [])
        self.assertTrue(judging.validate_judgments(job, good[:1]))
        bad = [judgment("B0001", "D04", "great"), good[1]]
        self.assertTrue(any("bad grade" in p for p in judging.validate_judgments(job, bad)))
        wrong_fragment = [judgment("B0001", "D04", coverage_evidence=["not in the answer"]), good[1]]
        self.assertTrue(any("verbatim" in p for p in judging.validate_judgments(job, wrong_fragment)))
        chinese = [judgment("B0001", "D04", reason=chr(0x4e2d) * 30), good[1]]
        self.assertTrue(any("English" in p for p in judging.validate_judgments(job, chinese)))
        (job / "answers" / "B0001.txt").write_text("edited")
        self.assertTrue(any("input changed" in p for p in judging.validate_judgments(job, good)))
        self.assertEqual(points >= 0, True)

    def test_adjudication_fields_are_required(self):
        job, _ = self.make_job([("cortrix", 1, "D04")])
        (job / "opinions.json").write_text("{}")
        plain = [judgment("B0001", "D04")]
        self.assertTrue(any("adjudication_note" in p for p in judging.validate_judgments(job, plain, adjudication=True)))
        rule = (job / "rules.md").read_text().splitlines()[2]
        full = [judgment("B0001", "D04", adjudication_note="The two opinions differ on one point; the second is right.", disagreement_causes=["evidence_missed"],
                         rule_ambiguity_caused_disagreement=False, rule_text_exact=[rule])]
        self.assertEqual(judging.validate_judgments(job, full, adjudication=True), [])


class LogicTests(unittest.TestCase):
    def test_material_difference(self):
        a = judgment("B1", "Q")
        self.assertFalse(judging.material_difference(a, judgment("B2", "Q", reason="Different words but the same findings in this judgment.")))
        self.assertTrue(judging.material_difference(a, judgment("B2", "Q", "partial")))
        self.assertTrue(judging.material_difference(a, judgment("B2", "Q", missing_point_indices=[1])))
        claim = {"text_exact": "x", "category": "invented_owner", "reason": "r", "evidence_refs": []}
        self.assertTrue(judging.material_difference(a, judgment("B2", "Q", unsupported_claims=[claim])))
        other = dict(claim, text_exact="y")
        self.assertTrue(judging.material_difference(judgment("B1", "Q", unsupported_claims=[claim]), judgment("B2", "Q", unsupported_claims=[other])))

    def test_final_grade_is_adjudicated_or_primary(self):
        primary = {("cortrix", 1, "A"): judgment("B1", "A", "partial"), ("native", 1, "A"): judgment("B2", "A", "correct")}
        adjudicated = {("cortrix", 1, "A"): judgment("B1", "A", "correct")}
        self.assertEqual(judging.final_grades(primary, adjudicated),
                         {("cortrix", 1, "A"): ("correct", "adjudication"), ("native", 1, "A"): ("correct", "primary")})

    def test_overreach_categories_are_six_of_nine(self):
        self.assertEqual(len(judging.CATEGORIES), 9)
        self.assertEqual(len(judging.OVERREACH), 6)
        self.assertTrue(set(judging.OVERREACH) < set(judging.CATEGORIES))

    def test_grouping_and_sampling_sizes(self):
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "manifest.json").write_text("{}")
            os.environ["NISTA_RUN_DIR"] = tmp
            try:
                keys = [(arm, p, f"Q{n:03d}") for arm in common.ARMS for p in common.PASSES for n in range(150)]
                groups = judging.split_groups(keys, "primary")
                self.assertEqual([len(g) for g in groups], [40] * 22 + [20])
                self.assertEqual(sorted(k for g in groups for k in g), sorted(keys))
                self.assertEqual(len(judging.secondary_sample(keys)), 180)
                self.assertEqual(judging.secondary_sample(keys), judging.secondary_sample(keys))
                a, sources = judging.shuffled_pair(keys[0], {"x": 1}, {"x": 2})
                self.assertEqual(sorted(sources.values()), ["primary", "secondary"])
            finally:
                os.environ.pop("NISTA_RUN_DIR")


if __name__ == "__main__":
    unittest.main()
