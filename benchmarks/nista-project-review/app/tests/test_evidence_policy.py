import unittest
from pm_mvp.evidence_policy import is_exemption_notice,named_assessment_authorities,withheld_evidence_result
from pm_mvp.contracts import ReviewResult


class ExemptionNoticeTests(unittest.TestCase):
    def test_two_year_withholding_keeps_every_reference_within_result_contract(self):
        evidence=[{'evidence_id':f'receipt-{i}',
                   'quote_en':'Exempt under Section 43 - Commercial interests'}
                  for i in range(18)]
        result=withheld_evidence_result(evidence)
        ReviewResult.model_validate({key:result[key] for key in ('claims','unknowns','suggested_actions')})
        references=[ref for claim in result['claims'] for ref in claim['evidence_ids']]
        self.assertEqual(references,[item['evidence_id'] for item in evidence])
        self.assertEqual(result['evidence'],evidence)
        self.assertTrue(all(claim['kind']=='disclosed' for claim in result['claims']))

    def test_withheld_status_requires_real_excerpts_and_never_claims_a_model_finding(self):
        evidence=[{'evidence_id':'receipt-1','quote_en':'Exempt under Section 43 - Commercial interests'}]
        result=withheld_evidence_result(evidence)
        self.assertEqual(result['evidence'],evidence)
        self.assertEqual(result['claims'][0]['evidence_ids'],['receipt-1'])
        self.assertEqual(result['result_origin'],'deterministic_source_availability_check')
        for invalid in ([],[{'evidence_id':'receipt-2','quote_en':'The project is delayed.'}]):
            with self.assertRaises(ValueError):withheld_evidence_result(invalid)

    def test_authority_names_are_extracted_without_inferring_an_actor(self):
        self.assertEqual(named_assessment_authorities("Infrastructure Project Authority's assessment"),['IPA'])
        self.assertEqual(named_assessment_authorities('NISTA assessment; separate SRO value'),['SRO','NISTA'])
        self.assertEqual(named_assessment_authorities('Delivery Confidence Assessment changed to Green'),[])

    def test_disclosed_formats(self):
        for text in ('Exempt under Section 43 - Commercial interests',
                     'Exempt under Section 43 – Commercial interests\u200b',
                     'Exempt under Section 43 (Commercial Interests)',
                     'Exempt under Section 43'):
            with self.subTest(text=text):self.assertTrue(is_exemption_notice(text))

    def test_substantive_content_is_not_an_exemption_only(self):
        for text in ('The project is on schedule.',
                     'Exempt under Section 43 - Commercial interests. Delivery is delayed.',
                     'Some costs are exempt under Section 43', ''):
            with self.subTest(text=text):self.assertFalse(is_exemption_notice(text))


if __name__=='__main__':unittest.main()
