import json
import unittest
from pathlib import Path

import helpers  # noqa: F401
import common

BUNDLE = common.BENCH_DIR.parent.parent / "results" / "published" / "cuad-test840-claude-2026-12-v1"

try:
    import numpy as np
    import analyze
    import cuad_metrics
except ImportError:
    np = None


@unittest.skipUnless(np, "numpy is not installed")
class CurveEncodingTests(unittest.TestCase):
    def test_round_trip(self):
        curve = [[0, 0, 2]] * 40 + [[1, 0, 1]] * 40 + [[2, 1, 0]] * 21
        self.assertEqual(len(curve), analyze.N_THRESHOLDS)
        rows = analyze.compress_curve(curve)
        self.assertEqual(rows, [[0, 0, 0, 2], [40, 1, 0, 1], [80, 2, 1, 0]])
        self.assertEqual(analyze.expand_curve(rows), curve)

    def test_sign_test(self):
        self.assertAlmostEqual(analyze.sign_p(75, 41), 0.0020493292522852594)
        self.assertEqual(analyze.sign_p(0, 0), 1.0)
        self.assertEqual(analyze.sign_p(5, 5), 1.0)
        self.assertAlmostEqual(analyze.sign_p(0, 5), 2 / 32)


@unittest.skipUnless(np and BUNDLE.is_dir(), "numpy or the published bundle is not available")
class PublishedBundleTests(unittest.TestCase):
    def test_analysis_is_reproduced_from_the_published_per_cell_data(self):
        result = analyze.compute(BUNDLE)
        self.assertEqual(json.loads((BUNDLE / "analysis.json").read_text()), json.loads(json.dumps(result)))

    def test_published_numbers(self):
        a = json.loads((BUNDLE / "analysis.json").read_text())
        arm = a["arms"]
        self.assertEqual((arm["tuned-sonnet"]["tp"], arm["tuned-sonnet"]["fp"], arm["tuned-sonnet"]["fn"], arm["tuned-sonnet"]["AUPR"]),
                         (425, 506, 108, 0.567))
        self.assertEqual({k: v["AUPR"] for k, v in arm.items()},
                         {"tuned-sonnet": 0.567, "tuned-haiku": 0.418, "tuned-opus": 0.554, "native-sonnet": 0.565, "native-haiku": 0.383,
                          "native-opus": 0.523, "default-sonnet": 0.596, "default-haiku": 0.386, "default-opus": 0.575})
        saving = a["token_savings"]["by_model"]
        self.assertEqual((saving["sonnet"]["over_100k_chars"]["median_saving_pct"], saving["haiku"]["over_100k_chars"]["median_saving_pct"]), (27.4, 45.2))
        self.assertEqual(saving["sonnet"]["over_100k_chars"]["total_saving_pct"], 9.9)
        fa = a["false_alarms"]["tuned_vs_native"]
        self.assertEqual([fa[m]["fp"] for m in ("sonnet", "haiku", "opus")], [[506, 568], [789, 1103], [465, 480]])

    def test_official_output_equals_recomputed_numbers(self):
        official = json.loads((BUNDLE / "official-evaluate-output.json").read_text())["by_arm_model"]
        arms = json.loads((BUNDLE / "analysis.json").read_text())["arms"]
        for label, line in official.items():
            x = arms[label]
            self.assertEqual(line, f"AUPR: {x['AUPR']:.3f}, Precision at 80% Recall: {x['Precision at 80% Recall']:.3f}, "
                                   f"Precision at 90% Recall: {x['Precision at 90% Recall']:.3f}", label)


class BundleStructureTests(unittest.TestCase):
    @unittest.skipUnless(BUNDLE.is_dir(), "the published bundle is not available")
    def test_validator(self):
        sys_path = Path(__file__).resolve().parent.parent / "tools"
        import importlib.util
        spec = importlib.util.spec_from_file_location("validate_bundle", sys_path / "validate_bundle.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        notes = module.validate(BUNDLE, skip_analysis=True)
        self.assertTrue(any("checksums" in n for n in notes))

    @unittest.skipUnless(BUNDLE.is_dir(), "the published bundle is not available")
    def test_manifest_pins(self):
        m = json.loads((BUNDLE / "manifest.json").read_text())
        self.assertEqual(m["software"]["cortrix_server"]["commit"], "62e6fd3d04c87f8ece320f74832cf5df59a896bd")
        self.assertEqual(m["software"]["cortrix_mcp"]["public_pin"]["commit"], "e7122e89310fff0d4a733614d898f0794cdee270")
        self.assertEqual(m["upstream"]["cuad_commit"], common.CUAD_COMMIT)
        self.assertEqual(m["upstream"]["data_zip_sha256"], common.DATA_ZIP_SHA256)
        self.assertEqual(m["runs"]["valid_sessions"], m["runs"]["sessions_total"])


if __name__ == "__main__":
    unittest.main()
