"""Money grounding regression checks; synthetic data only."""
import unittest
from pm_mvp.money import validate_money,literal_money_annotations


class MoneyGroundingTests(unittest.TestCase):
    def setUp(self):
        self.excerpts=['The departmentally agreed Whole Life Cost remained at £546,650.']
        self.facts={'Whole Life Cost (£m, Presented in 2024/25 Real Prices)':'525.5'}

    def test_original_amount_and_explicit_table_unit_pass(self):
        validate_money('原文为£546,650；表格为525.5百万英镑，口径待确认。',self.excerpts,self.facts)
        validate_money('表格为525.50 million GBP。',self.excerpts,self.facts)

    def test_observed_false_magnitude_is_rejected(self):
        with self.assertRaises(ValueError):validate_money('部门商定成本为54.665亿英镑。',self.excerpts,self.facts)

    def test_unnecessary_even_equivalent_conversion_is_rejected(self):
        with self.assertRaises(ValueError):validate_money('表格为5.255亿英镑。',self.excerpts,self.facts)

    def test_observed_parenthetical_multiplier_is_rejected(self):
        for text in ('成本546,650（英镑千）。','成本546,650（千英镑）。','成本546,650英镑（千）。'):
            with self.subTest(text=text),self.assertRaises(ValueError):validate_money(text,self.excerpts,self.facts)

    def test_currency_prefix_cannot_hide_a_chinese_multiplier(self):
        with self.assertRaises(ValueError):validate_money('成本£546,650千。',self.excerpts,self.facts)

    def test_missing_source_unit_is_not_filled(self):
        with self.assertRaises(ValueError):validate_money('成本为253.89百万英镑。',['from £253.20m to £253.89'],{})
        validate_money('原文为£253.20m至£253.89，后者单位未写明。',['from £253.20m to £253.89'],{})

    def test_date_count_and_no_money_do_not_trigger(self):
        validate_money('2026年结束，有10万个用户，未披露金额。',[],{})

    def test_other_projects_amount_does_not_authorize_claim(self):
        with self.assertRaises(ValueError):validate_money('成本£999m。',self.excerpts,self.facts)

    def test_explicit_suffix_is_known_without_inventing_price_basis(self):
        actual=literal_money_annotations('Cost £1,234.5m; benefits GBP 8.2bn.')
        self.assertEqual([r['literal'] for r in actual],['£1,234.5m','GBP 8.2bn'])
        self.assertEqual([r['literal_multiplier'] for r in actual],[1000000,1000000000])
        self.assertTrue(all(r['price_basis']=='not_determined_by_currency_or_suffix' for r in actual))

    def test_neighboring_suffix_is_not_inherited(self):
        actual=literal_money_annotations('from £253.20m to £253.89')
        self.assertEqual([r['explicit_scale_suffix'] for r in actual],['m',None])
        self.assertEqual(actual[1]['literal_multiplier'],1)
        self.assertEqual(actual[1]['currency'],'GBP')

    def test_plain_currency_does_not_invent_reporting_scale(self):
        actual=literal_money_annotations('Disclosed £546,650.')
        self.assertEqual(actual[0]['literal'],'£546,650')
        self.assertIsNone(actual[0]['explicit_scale_suffix'])
        self.assertEqual(actual[0]['literal_multiplier'],1)
        self.assertEqual(literal_money_annotations('31/03/2030 and 458 places'),[])


if __name__=='__main__':unittest.main()
