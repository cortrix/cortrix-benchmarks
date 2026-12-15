"""Question, reference and rubric files, the data identity script and static properties of the package."""
import ast
import json
import re
import unittest
from collections import Counter

from helpers import ROOT
import fetch_nista

CJK = re.compile("[" + chr(0x4e00) + "-" + chr(0x9fff) + "]")
FAMILIES = {"core_review": 22, "table_lookup": 19, "rating_authority": 19, "narrative_evidence": 18, "cross_year_table": 18,
            "cross_year_narrative": 18, "multi_project": 18, "missing_evidence": 18}


class QuestionTests(unittest.TestCase):
    def setUp(self):
        self.q = json.loads((ROOT / "questions/questions.json").read_text())

    def test_counts_and_families(self):
        self.assertEqual(len(self.q), 150)
        self.assertEqual(len({x["question_id"] for x in self.q}), 150)
        self.assertEqual(dict(Counter(x["family"] for x in self.q)), FAMILIES)

    def test_groups_are_defined_up_front(self):
        self.assertEqual(Counter(x["group"] for x in self.q), {"answerable": 132, "missing_evidence": 18})
        self.assertTrue(all((x["group"] == "missing_evidence") == (x["family"] == "missing_evidence") for x in self.q))

    def test_question_fields(self):
        for x in self.q:
            self.assertEqual(sorted(x), sorted(["question_id", "family", "group", "project_ids", "reporting_years", "query_en", "task"]))
            self.assertTrue(x["task"].endswith(x["query_en"]))

    def test_questions_are_english_and_names_are_masked(self):
        self.assertFalse(CJK.search(json.dumps(self.q, ensure_ascii=False)))

    def test_question_and_rubric_directories_hold_only_the_current_files(self):
        self.assertEqual([p.name for p in (ROOT / "questions").iterdir()], ["questions.json"])
        self.assertEqual([p.name for p in (ROOT / "rubric").iterdir()], ["rules.md"])

    def test_references_and_criteria_cover_exactly_the_questions(self):
        ids = {x["question_id"] for x in self.q}
        refs = json.loads((ROOT / "references/reference-answers.json").read_text())
        self.assertEqual({r["question_id"] for r in refs}, ids)
        self.assertEqual(len(refs), 150)
        crit = json.loads((ROOT / "references/judge-criteria.json").read_text())
        self.assertEqual(set(crit), ids)
        self.assertFalse(CJK.search(json.dumps(crit, ensure_ascii=False)))
        self.assertFalse(CJK.search(json.dumps(refs, ensure_ascii=False)))

    def test_every_criterion_has_a_family_and_the_same_family_as_its_question(self):
        crit = json.loads((ROOT / "references/judge-criteria.json").read_text())
        for x in self.q:
            self.assertEqual(crit[x["question_id"]]["family"], x["family"])


class DataIdentityTests(unittest.TestCase):
    def test_files_are_recorded(self):
        self.assertEqual(set(fetch_nista.FILES), {"nista-2024-25.csv", "nista-2025-26.csv"})
        self.assertEqual([fetch_nista.FILES[n]["data_rows"] for n in sorted(fetch_nista.FILES)], [213, 189])

    def test_verify_bytes_detects_changes(self):
        self.assertTrue(fetch_nista.verify_bytes("nista-2024-25.csv", b"a,b\n1,2\n"))
        self.assertTrue(fetch_nista.verify_bytes("nista-2025-26.csv", b"\xff\xfe"))

    def test_no_csv_is_committed(self):
        self.assertEqual(list(ROOT.rglob("*.csv")), [])


class PackageTests(unittest.TestCase):
    def test_every_python_file_parses(self):
        files = [p for p in ROOT.rglob("*.py") if "__pycache__" not in p.parts]
        self.assertGreater(len(files), 40)
        for p in files:
            ast.parse(p.read_text(encoding="utf-8"), filename=str(p))

    def test_documents_prompts_and_code_have_no_cjk(self):
        for folder in ("docs", "prompts", "rubric", "runner", "tools", "tests"):
            for p in (ROOT / folder).rglob("*"):
                if p.is_file() and "__pycache__" not in p.parts and p.suffix in (".md", ".py", ".json", ".sh", ".mjs", ".yml", ".c"):
                    self.assertFalse(CJK.search(p.read_text(encoding="utf-8")), str(p))
        self.assertFalse(CJK.search((ROOT / "README.md").read_text(encoding="utf-8")))

    def test_required_documents_exist(self):
        for name in ("README.md", "docs/methodology.md", "docs/result-interpretation.md", "docs/reproduction.md", "rubric/rules.md",
                     "prompts/judge-primary.md", "prompts/judge-adjudication.md", "prompts/answer-side.md"):
            self.assertTrue((ROOT / name).is_file(), name)

    def test_judge_prompts_are_english_and_state_the_fixed_rules(self):
        text = (ROOT / "prompts/judge-primary.md").read_text()
        self.assertIn("{N}", text)
        self.assertIn("rules.md", text)
        self.assertIn("same rules", text)


if __name__ == "__main__":
    unittest.main()
