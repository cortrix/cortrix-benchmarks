import json
import tempfile
import unittest
from pathlib import Path

import helpers  # noqa: F401  (sets sys.path)
import common
import postprocess

CTX = helpers.CONTEXT


class LocateTests(unittest.TestCase):
    def test_exact_normalized_and_missing(self):
        self.assertEqual(postprocess.locate("beta\n\ngamma", CTX), ("beta\n\ngamma", "exact"))
        self.assertEqual(postprocess.locate("beta gamma delta.", CTX), ("beta\n\ngamma   delta.", "normalized"))
        self.assertEqual(postprocess.locate("Alpha beta", CTX), ("Alpha  beta", "normalized"))
        self.assertEqual(postprocess.locate("missing text", CTX), (None, None))
        self.assertEqual(postprocess.locate("\t\t", CTX), (None, None))

    def test_parse_answer(self):
        self.assertEqual(postprocess.parse_answer('{"spans": []}'), ([], "strict"))
        self.assertEqual(postprocess.parse_answer('```json\n{"spans": []}\n```'), ([], "fenced"))
        self.assertEqual(postprocess.parse_answer("nope")[1], "invalid")
        self.assertEqual(postprocess.parse_answer('{"spans": "x"}')[1], "invalid")

    def test_best_score_uses_normalized_containment(self):
        hits = [{"score": 1.0, "norm": ["alpha beta gamma delta"]}, {"score": 0.2, "norm": ["x"]}, {"score": None, "norm": ["zzz"]}]
        self.assertEqual(postprocess.best_score("beta gamma", hits), 1.0)
        self.assertIsNone(postprocess.best_score("zzz", hits))
        self.assertIsNone(postprocess.best_score("absent", hits))


class ProbabilityTests(unittest.TestCase):
    def test_no_band_touches_the_official_boundary(self):
        for level, p in common.LEVEL_PROB.items():
            lo, hi = p - common.TIE_BAND, p + common.TIE_BAND
            if level >= common.WORKING_POINT_MIN_LEVEL:
                self.assertTrue(lo > common.OFFICIAL_THRESHOLD and hi > common.OFFICIAL_THRESHOLD, level)
            else:
                self.assertTrue(lo < common.OFFICIAL_THRESHOLD and hi < common.OFFICIAL_THRESHOLD, level)
        self.assertEqual(common.LEVEL_PROB, {5: 0.90, 4: 0.75, 3: 0.60, 2: 0.35, 1: 0.15})
        self.assertEqual(common.TIE_BAND, 0.04)

    def test_rank_offsets(self):
        items = [(("q1", "a"), 5, 0.9), (("q2", "b"), 5, 0.1), (("q3", "c"), 5, 0.5), (("q4", "d"), 5, None),
                 (("q5", "e"), 4, 0.3), (("q6", "f"), 5, 0.5)]
        o = postprocess.rank_offsets(items)
        self.assertEqual(o[("q1", "a")], 0.04)  # best in its level
        self.assertAlmostEqual(o[("q4", "d")], -0.04)  # a missing score ranks last
        self.assertTrue(o[("q3", "c")] > o[("q6", "f")] > o[("q2", "b")])  # tie on 0.5 broken by key, then 0.1
        self.assertEqual(o[("q5", "e")], 0.0)  # alone in its level
        self.assertAlmostEqual(o[("q2", "b")], 0.04 * (1 - 2 * 3 / 4))
        self.assertTrue(all(abs(v) <= 0.04 + 1e-12 for v in o.values()))

    def test_process_and_assign_probabilities(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            test_json = helpers.write_test_json(tmp / "test.json")
            sessions = []
            hit = lambda score, content: {"rerank_score": score, "content": content, "parent_content": ""}
            for name, answer, hits in [
                ("s1", {"spans": [{"text": "beta gamma delta.", "level": 5}, {"text": "not in contract", "level": 4},
                                  {"text": "Epsilon zeta", "level": 2}, {"text": "eta", "level": 9}]},
                 [hit(0.8, "beta\n\ngamma   delta."), hit(0.1, "Epsilon zeta")]),
                ("s2", {"spans": [{"text": "Epsilon zeta eta", "level": 5}]}, [hit(0.3, "Epsilon zeta eta theta.")]),
            ]:
                f = tmp / name
                f.mkdir()
                common.save_json(f / "cell.json", {"qa_id": f"Synthetic Contract__{name}", "title": "Synthetic Contract"})
                common.save_json(f / "metrics.json", {"valid": True})
                (f / "answer.txt").write_text(json.dumps(answer))
                body = json.dumps({"data": {"results": hits}})
                (f / "queries.jsonl").write_text(json.dumps({"target": "/api/v1/query", "method": "POST", "status": 200, "response_body": body}) + "\n")
                sessions.append(f)
            out = postprocess.process(sessions[0], test_json)
            self.assertEqual((out["spans_returned"], out["spans_exact"], out["spans_normalized"], out["spans_dropped"]), (4, 1, 1, 2))
            statuses = [r["status"] for r in out["detail"]]
            self.assertEqual(statuses, ["kept", "dropped_not_in_contract", "kept", "dropped_malformed"])
            kept5 = out["detail"][0]
            self.assertEqual(kept5["text"], "beta\n\ngamma   delta.")  # mapped back to the original substring
            self.assertEqual(kept5["rerank_score"], 0.8)
            postprocess.process(sessions[1], test_json)
            postprocess.assign_probabilities(sessions)
            pp1, pp2 = (common.load_json(s / "postprocess.json") for s in sessions)
            by = {(i, r["level"]): r for i, pp in ((1, pp1), (2, pp2)) for r in pp["detail"] if r["status"] == "kept"}
            # level 5 holds two spans: the one with the higher rerank score gets +0.04, the other -0.04
            self.assertAlmostEqual(by[(1, 5)]["probability"], 0.94)
            self.assertAlmostEqual(by[(2, 5)]["probability"], 0.86)
            self.assertAlmostEqual(by[(1, 2)]["probability"], 0.35)  # alone in its level: no offset
            self.assertTrue(all(0.5 < p["probability"] for p in pp1["nbest"] if p["text"].startswith("beta")))
            self.assertEqual(pp1["probabilities_assigned_over"], 2)


if __name__ == "__main__":
    unittest.main()
