import importlib.util
import os
import random
import tempfile
import unittest
from pathlib import Path

import helpers  # noqa: F401

try:
    import numpy as np
    import cuad_metrics
except ImportError:  # numpy missing
    np = None


@unittest.skipUnless(np, "numpy is not installed")
class CountTests(unittest.TestCase):
    def test_thresholds(self):
        t = cuad_metrics.THRESHOLDS
        self.assertEqual(len(t), 101)
        self.assertAlmostEqual(t[0], 0.99)
        self.assertAlmostEqual(t[98], 0.01)
        self.assertEqual(t[-2:], [0.001, 0.0])

    def test_jaccard_and_match(self):
        self.assertEqual(cuad_metrics.get_jaccard("The Party, Inc.", "the party inc"), 1.0)
        self.assertEqual(cuad_metrics.get_jaccard("a/b", "a b"), 1.0)
        self.assertAlmostEqual(cuad_metrics.get_jaccard("a b c d", "a b"), 0.5)
        self.assertTrue(cuad_metrics.is_match("a b c d", "a b", "Contract__Other"))  # 0.5 counts
        self.assertFalse(cuad_metrics.is_match("a b c d e", "a b", "Contract__Other"))
        self.assertTrue(cuad_metrics.is_match("ACME", "agreement between ACME and BOB LLC today", "Contract__Parties"))
        self.assertFalse(cuad_metrics.is_match("ACME", "agreement between ACME and BOB LLC today", "Contract__Other"))

    def test_cell_counts(self):
        key = "C__Other"
        self.assertEqual(cuad_metrics.cell_counts([], ["x", "y"], key), (0, 2, 0))
        self.assertEqual(cuad_metrics.cell_counts(["a b"], [], key), (0, 0, 1))
        self.assertEqual(cuad_metrics.cell_counts(["a b", "c d"], ["a b", "c d", "zz"], key), (2, 1, 0))
        # two predictions matching one gold span: one true positive, no false positive
        self.assertEqual(cuad_metrics.cell_counts(["a b c"], ["a b c", "a b c d"], key), (1, 0, 0))

    def test_preds_at(self):
        nbest = [{"text": "a", "probability": 0.9}, {"text": "", "probability": 0.99}, {"text": "b", "probability": 0.5},
                 {"text": "c", "probability": 0.51}, {"text": "a", "probability": 0.2}]
        self.assertEqual(cuad_metrics.preds_at(nbest, 0.5), ["c"])  # strictly greater; a repeated text keeps its last probability
        self.assertEqual(cuad_metrics.preds_at(nbest, 0.0), ["a", "b", "c"])

    def test_aupr_on_a_toy_curve(self):
        # one cell, gold 2; predictions at thresholds: tp1 fp0 from index 40, tp2 fp1 from index 80
        counts = np.zeros((101, 3))
        counts[:40] = [0, 0, 2]
        counts[40:80] = [1, 0, 1]
        counts[80:] = [2, 1, 0]
        precisions, recalls = cuad_metrics.curve_points(counts)
        self.assertEqual(precisions[0], 1.0)
        self.assertTrue(np.isnan(precisions[1]))
        area = cuad_metrics.aupr(counts)
        # processed precision from the right: 2/3 at recall 1, 1 at recall 0.5, trapezoids over recall 0 -> 0.5 -> 1
        self.assertAlmostEqual(area, 0.5 * (1 + 1) / 2 + 0.5 * (1 + 2 / 3) / 2, places=6)
        self.assertEqual(cuad_metrics.prec_at_recall(counts, 0.9), 2 / 3)

    def test_nan_precision_is_replaced_from_the_right(self):
        self.assertEqual(cuad_metrics.process_precisions([1.0, float("nan"), 0.5, 0.2]), [1.0, 0.5, 0.5, 0.2])


def load_official(evaluate_py: str, category_csv: str):
    """Import the user's unmodified evaluate.py from a scratch folder that also holds category_descriptions.csv."""
    folder = Path(tempfile.mkdtemp())
    (folder / "evaluate.py").write_bytes(Path(evaluate_py).read_bytes())
    (folder / "category_descriptions.csv").write_bytes(Path(category_csv).read_bytes())
    spec = importlib.util.spec_from_file_location("cuad_evaluate", folder / "evaluate.py")
    module = importlib.util.module_from_spec(spec)
    here = os.getcwd()
    os.chdir(folder)
    try:
        spec.loader.exec_module(module)
    finally:
        os.chdir(here)
    return module


OFFICIAL = os.environ.get("CUAD_EVALUATE_PY")
OFFICIAL_CSV = os.environ.get("CUAD_CATEGORY_DESCRIPTIONS")


@unittest.skipUnless(np and OFFICIAL and OFFICIAL_CSV,
                     "set CUAD_EVALUATE_PY and CUAD_CATEGORY_DESCRIPTIONS to the upstream files to compare with the official script")
class AgainstOfficialScript(unittest.TestCase):
    """The reimplementation must give the official script's numbers on random synthetic questions."""

    def test_random_questions(self):
        ev = load_official(OFFICIAL, OFFICIAL_CSV)
        rng = random.Random(7)
        vocab = ["alpha", "beta", "gamma", "delta", "Epsilon.", "zeta,", "eta/theta", "iota", "kappa;", "lambda:"]
        sentence = lambda: " ".join(rng.choice(vocab) for _ in range(rng.randint(1, 6)))
        gold, nbest = {}, {}
        for i in range(60):
            key = f"Contract {i}__" + ("Parties" if i % 7 == 0 else "Other")
            gold[key] = [sentence() for _ in range(rng.choice([0, 0, 1, 2, 3]))]
            nbest[key] = [{"text": rng.choice(gold[key] + [sentence(), sentence()]) if rng.random() < 0.7 or not gold[key] else sentence(),
                           "probability": rng.choice([0.9, 0.75, 0.6, 0.35, 0.15]) + rng.uniform(-0.04, 0.04)}
                          for _ in range(rng.randint(0, 5))]
        for conf in (0.5, 0.3, 0.0):
            official_preds = ev.get_preds(nbest, conf)
            for key in gold:
                a = ev.compute_precision_recall({key: gold[key]}, {key: official_preds[key]})
                tp, fp, fn = cuad_metrics.cell_counts(gold[key], cuad_metrics.preds_at(nbest[key], conf), key)
                self.assertEqual(sorted(official_preds[key]), sorted(cuad_metrics.preds_at(nbest[key], conf)))
                if gold[key] and tp + fp:
                    self.assertAlmostEqual(a[0], tp / (tp + fp))
                if gold[key]:
                    self.assertAlmostEqual(a[1], tp / (tp + fn))
        pooled = np.array([cuad_metrics.curve_counts(gold, nbest)[k] for k in sorted(gold)], dtype=float).sum(0)
        precisions, recalls, confs = ev.get_precisions_recalls(nbest, gold)
        self.assertAlmostEqual(ev.get_aupr(precisions, recalls), cuad_metrics.aupr(pooled), places=9)
        self.assertEqual(ev.get_prec_at_recall(precisions, recalls, confs, 0.8)[0], cuad_metrics.prec_at_recall(pooled, 0.8))
        self.assertEqual(ev.get_prec_at_recall(precisions, recalls, confs, 0.9)[0], cuad_metrics.prec_at_recall(pooled, 0.9))


if __name__ == "__main__":
    unittest.main()
