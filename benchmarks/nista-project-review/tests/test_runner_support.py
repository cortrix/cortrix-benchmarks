"""Pure-logic tests of the runner: answer rendering, metrics, spend settings and configuration. No model, service or data."""
import json
import os
import subprocess
import sys
import unittest

from helpers import ROOT
import metrics
import render_answer

APP = ROOT / "app"


class RenderTests(unittest.TestCase):
    RESULT = {
        "source_facts": [
            {"source_kind": "table", "fact_ref": "r1::End Date", "record_key": "r1", "source_column": "End Date", "value": "15/12/2028",
             "report_year": "2025-26", "record_ordinal": 173},
            {"source_kind": "table", "fact_ref": "r1::Start Date", "record_key": "r1", "source_column": "Start Date", "value": "",
             "report_year": "2025-26", "record_ordinal": 173},
            {"source_kind": "narrative", "evidence_id": "e1", "record_key": "r1", "source_column": "Schedule Narrative", "value": "moved to 15/12/28",
             "source_column_text": "The end date moved to 15/12/28 for contingency.", "report_year": "2025-26", "record_ordinal": 173}],
        "evidence": [{"evidence_id": "e1", "report_year": "2025-26", "source_column": "Schedule Narrative", "quote_en": "moved to 15/12/28"}],
        "claims": [{"kind": "needs_confirmation", "judgment_type": "gap", "text_zh": "text", "evidence_ids": ["e1"], "fact_refs": ["r1::End Date"]}],
        "unknowns": ["unknown one"], "suggested_actions": ["ask one"], "application_notices": ["notice"], "date_relation_checks": []}

    def test_every_displayed_part_is_written(self):
        text = render_answer.render(self.RESULT)
        for part in ("15/12/2028", "(empty in the original, not disclosed)", "The end date moved to 15/12/28 for contingency.",
                     "moved to 15/12/28", "unknown one", "ask one", "notice", "[gap] text", "Original disclosures"):
            self.assertIn(part, text)

    def test_failed_run_becomes_a_status_line(self):
        packet = {"arm": "cortrix", "result": {"state": "failed", "error_code": "SOURCE_MISMATCH"}}
        self.assertIn("SOURCE_MISMATCH", render_answer.answer_text(packet))
        self.assertIn("No final answer", render_answer.answer_text({"arm": "native", "answer": "", "deferred": ["native_execution_anomaly"]}))
        self.assertEqual(render_answer.answer_text({"arm": "native", "answer": "final text"}), "final text")


class MetricsTests(unittest.TestCase):
    def test_list_price(self):
        self.assertEqual(metrics.list_price_micros(1_000_000, 0), 2_000_000)
        self.assertEqual(metrics.list_price_micros(0, 1_000_000), 8_000_000)

    def test_literal_counts(self):
        source = "End 15/12/2028 rating AMBER cost 1,234.5 owner"
        matches, distinct = metrics.literal_counts("Ends 15/12/2028, rating AMBER, cost 1,234.5 and 99.", source)
        self.assertEqual((matches, distinct), (3, 4))


class SpendSettingsTests(unittest.TestCase):
    def run_python(self, code, **env):
        merged = {**os.environ, "PM_DATA_DIR": "/tmp/pm-test-unused", **env}
        return subprocess.run([sys.executable, "-c", code], cwd=APP, env=merged, capture_output=True, text=True)

    def test_defaults_are_100_cny_and_80_percent(self):
        result = self.run_python("from pm_mvp.budget import LIMIT_MICROS, STOP_MICROS; print(LIMIT_MICROS, STOP_MICROS)")
        self.assertEqual(result.stdout.split(), ["100000000", "80000000"])

    def test_cap_and_threshold_come_from_the_environment(self):
        result = self.run_python("from pm_mvp.budget import LIMIT_MICROS, STOP_MICROS; print(LIMIT_MICROS, STOP_MICROS)",
                                 PM_BUDGET_CAP_CNY="50", PM_BUDGET_STOP_FRACTION="0.5")
        self.assertEqual(result.stdout.split(), ["50000000", "25000000"])

    def test_invalid_values_are_rejected(self):
        self.assertNotEqual(self.run_python("import pm_mvp.budget", PM_BUDGET_CAP_CNY="0").returncode, 0)
        self.assertNotEqual(self.run_python("import pm_mvp.budget", PM_BUDGET_STOP_FRACTION="1.5").returncode, 0)

    def test_urls_and_ports_come_from_the_environment(self):
        result = self.run_python("from pm_mvp import settings; print(settings.APP_URL, settings.PROXY_URL, settings.CORE_URL)",
                                 PM_APP_URL="http://127.0.0.1:9001/", PM_PROXY_URL="http://127.0.0.1:9002", PM_CORE_URL="http://127.0.0.1:9003")
        self.assertEqual(result.stdout.split(), ["http://127.0.0.1:9001", "http://127.0.0.1:9002", "http://127.0.0.1:9003"])

    def test_no_fixed_ports_in_the_runner(self):
        for path in (ROOT / "runner").rglob("*.py"):
            text = path.read_text()
            self.assertNotRegex(text, r"\b(?:8846|8847|19460)\b", str(path))


if __name__ == "__main__":
    unittest.main()
