"""Exercise exact source-list retrieval across chunk boundaries and result limits."""
import unittest
from pm_mvp.baselines import retain_source_lists


class LexicalListTests(unittest.TestCase):
    def fixture(self):
        column = 'Departmental Commentary on Delivery Confidence Assessment Rating'
        parts = ['Short staffing reduces delivery capacity', 'Complex approvals delay decisions',
                 'Supplier capacity limits installation pace']
        fact = {'record_key': 'unseen-record', 'raw_fields': {column: 'Key pressures include:\n\n' + ';\n'.join(parts) + '.'}}
        rows = [{'child_id': str(index), 'content': text} for index, text in enumerate(parts)]
        rows += [{'child_id': 'other', 'content': 'Unrelated budget disclosure.'}]
        return fact, rows

    def test_missing_list_companions_are_real_ranked_results_inside_top_k(self):
        fact, rows = self.fixture()
        chosen, groups = retain_source_lists(fact, [rows[0], rows[3]], rows, 3)
        self.assertEqual({row['content'] for row in chosen}, {row['content'] for row in rows[:3]})
        self.assertEqual(len(chosen), 3)
        self.assertTrue(groups[0]['complete_within_top_k'])

    def test_a_later_list_item_can_recover_preceding_items(self):
        fact, rows = self.fixture()
        chosen, _ = retain_source_lists(fact, [rows[2], rows[3]], rows, 3)
        self.assertEqual({row['child_id'] for row in chosen}, {'0', '1', '2'})

    def test_unmatched_list_does_not_leak_into_an_unrelated_result(self):
        fact, rows = self.fixture()
        chosen, groups = retain_source_lists(fact, [rows[3]], rows, 5)
        self.assertEqual(chosen, [rows[3]])
        self.assertEqual(groups, [])

    def test_result_budget_cannot_be_exceeded_for_a_large_group(self):
        fact, rows = self.fixture()
        chosen, groups = retain_source_lists(fact, [rows[0], rows[3]], rows, 2)
        self.assertEqual(len(chosen), 2)
        self.assertFalse(groups[0]['complete_within_top_k'])

    def test_missing_or_paraphrased_chunk_is_not_fabricated_from_raw_source(self):
        fact, rows = self.fixture()
        candidates = [rows[0], rows[1], rows[3], {'child_id': 'paraphrase', 'content': 'Suppliers have limited capacity.'}]
        chosen, groups = retain_source_lists(fact, [rows[0], rows[3]], candidates, 5)
        self.assertEqual(chosen, [rows[0], rows[3]])
        self.assertEqual(groups, [])

    def test_one_chunk_covering_multiple_items_is_never_duplicated(self):
        fact, rows = self.fixture()
        combined = {'child_id': 'combined', 'content': rows[0]['content'] + '; ' + rows[1]['content']}
        chosen, _ = retain_source_lists(fact, [combined, rows[2]], [combined, rows[2]], 5)
        self.assertEqual(len(chosen), 2)
        self.assertEqual(len({row['child_id'] for row in chosen}), 2)


if __name__ == '__main__':
    unittest.main()
