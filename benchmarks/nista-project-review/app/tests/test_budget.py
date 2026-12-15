"""Budget failures, persistence and concurrency without paid API calls."""
import concurrent.futures
import json
import tempfile
import unittest
from pathlib import Path
from pm_mvp.budget import Ledger, BudgetExceeded, LIMIT_MICROS


class BudgetTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name)/'ledger.sqlite'
        self.ledger = Ledger(self.path)

    def tearDown(self):
        self.temp.cleanup()

    def test_restart_preserves_pending_and_settled_charges(self):
        amount = self.ledger.reserve('first', 'run')
        self.ledger.settle('first', {'prompt_tokens': 100, 'completion_tokens': 20})
        self.ledger.reserve('second', 'run')
        reopened = Ledger(self.path)
        self.assertEqual(reopened.snapshot()['request_count'], 2)
        self.assertEqual(reopened.snapshot()['unresolved_count'], 1)
        with reopened.connect() as db:
            total = db.execute('SELECT SUM(COALESCE(charged_micros,reserved_micros)) FROM charges').fetchone()[0]
        self.assertEqual(total, amount + 360)

    def test_failed_call_keeps_reservation_and_retry_is_a_new_charge(self):
        self.ledger.reserve('failed', 'run')
        self.ledger.settle('failed', None)
        self.ledger.reserve('retry', 'run')
        self.assertEqual(self.ledger.snapshot()['request_count'], 2)
        self.assertEqual(self.ledger.snapshot()['unresolved_count'], 2)

    def test_duplicate_id_does_not_consume_another_reservation(self):
        self.ledger.reserve('same', 'run')
        with self.assertRaises(ValueError):
            self.ledger.reserve('same', 'run')
        self.assertEqual(self.ledger.snapshot()['request_count'], 1)

    def test_parallel_requests_never_exceed_cap(self):
        def attempt(i):
            try:
                self.ledger.reserve(str(i), 'parallel')
                return True
            except BudgetExceeded:
                return False
        with concurrent.futures.ThreadPoolExecutor(max_workers=16) as pool:
            accepted = sum(pool.map(attempt, range(170)))
        self.assertEqual(accepted, LIMIT_MICROS // self.ledger.upper_cost(1_000_000, 4096))
        with self.ledger.connect() as db:
            self.assertLessEqual(db.execute('SELECT SUM(reserved_micros) FROM charges').fetchone()[0], LIMIT_MICROS)

    def test_invalid_usage_does_not_release_budget(self):
        for i, usage in enumerate([{}, {'prompt_tokens': -1, 'completion_tokens': 0}, {'prompt_tokens': '100', 'completion_tokens': 1}]):
            self.ledger.reserve(str(i), 'invalid')
            self.ledger.settle(str(i), usage)
        self.assertEqual(self.ledger.snapshot()['unresolved_count'], 3)

    def test_model_round_limit_survives_restart(self):
        for index in range(3):
            self.ledger.reserve(str(index),'same-run',max_requests=3)
            self.ledger.settle(str(index),{'prompt_tokens':10,'completion_tokens':10})
        with self.assertRaises(BudgetExceeded):
            Ledger(self.path).reserve('fourth','same-run',max_requests=3)
        self.assertEqual(self.ledger.snapshot()['request_count'],3)

    def test_request_ordinals_are_stable_and_per_run(self):
        self.ledger.reserve('a','first-run')
        self.ledger.reserve('b','second-run')
        self.ledger.reserve('c','first-run')
        self.ledger.reserve('d','first-run')
        reopened=Ledger(self.path)
        self.assertEqual([reopened.request_ordinal(key) for key in ['a','b','c','d']],[1,1,2,3])

    def test_execution_window_preserves_unresolved_reservations_and_request_cap(self):
        limits = self.path.with_suffix('.sqlite.limits.json')
        limits.write_text(json.dumps({'max_total_micros': 15_000_000, 'max_total_requests': 2}))
        self.ledger.reserve('a', 'r', 1_000_000)
        with self.assertRaises(BudgetExceeded): Ledger(self.path).reserve('b', 'r', 1_000_000)
        self.ledger.settle('a', {'prompt_tokens': 100, 'completion_tokens': 100})
        self.ledger.reserve('b', 'r', 1_000_000)
        self.ledger.settle('b', {'prompt_tokens': 100, 'completion_tokens': 100})
        with self.assertRaises(BudgetExceeded): Ledger(self.path).reserve('c', 'r')
        self.assertEqual(self.ledger.snapshot()['request_count'], 2)

    def test_execution_window_cannot_increase_global_cap_and_invalid_file_fails_closed(self):
        limits = self.path.with_suffix('.sqlite.limits.json')
        limits.write_text(json.dumps({'max_total_micros': LIMIT_MICROS * 2, 'max_total_requests': 1000}))
        with self.assertRaises(BudgetExceeded): self.ledger.reserve('a', 'r', 100_000_000)
        limits.write_text('{malformed')
        with self.assertRaises(ValueError): self.ledger.reserve('b', 'r')
        self.assertEqual(self.ledger.snapshot()['request_count'], 0)


if __name__ == '__main__':
    unittest.main()
