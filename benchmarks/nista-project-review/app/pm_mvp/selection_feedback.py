"""Report mechanical draft defects to the existing review turn without editing answers."""
import re
from .data import dumps
from .relation_policy import coverage_groups, explicit_pressure_task


def review_feedback(parsed, facts, evidence, task):
    from .structural import TypedModelResultOperands, validate_typed_dates

    report = {'schema_version': 'selection_feedback', 'issues': [],
              'coverage_groups': [], 'mechanical_validation_passed': False,
              'semantic_correctness_verified': False}
    try:
        selected = TypedModelResultOperands.model_validate(parsed).model_dump()
    except ValueError:
        report['issues'].append({'code': 'INVALID_SELECTION_SCHEMA',
                                 'instruction': 'Use the original typed schema; do not invent fields or references.'})
        return report
    pressures = set()
    for index, item in enumerate(selected['judgments']):
        if item['relation'] != 'pressure_and_response':
            continue
        pressures.update(item['pressure_refs'])
        if item['fact_refs']:
            report['issues'].append({'code': 'PRESSURE_FACT_REFS_NOT_ALLOWED',
                                     'judgment_index': index,
                                     'instruction': 'This relation requires fact_refs=[] and separate actual narrative pressure/response support. A rating is not pressure.'})
    groups = coverage_groups(facts, evidence) if (explicit_pressure_task(task) or any(
        item['relation'] == 'pressure_and_response' for item in selected['judgments'])) else []
    for group in groups:
        items = [{'evidence_ids': item['evidence_ids'],
                  'selected_as_pressure': bool(pressures.intersection(item['evidence_ids'])),
                  'retrieved': bool(item['evidence_ids'])} for item in group['items']]
        report['coverage_groups'].append({'group_id': group['group_id'], 'record_key': group['record_key'],
                                          'source_column': group['source_column'], 'items': items})
    by_id = {item['evidence_id']: item for item in evidence}
    for index, item in enumerate(selected['unknowns']):
        if item['aspect'] != 'receiving_owner':
            continue
        # These literal cues focus source review; they do not identify a receiver or decide correctness.
        references = [ref for ref in item['evidence_ids'] if ref in by_id and re.search(
            r'\b(?:managed|operated|owned|delivered|led)\s+by\b|\bresponsib(?:le|ility)\s+for\b',
            by_id[ref]['quote_en'], re.IGNORECASE)]
        if references:
            report['issues'].append({'code': 'EXPLICIT_OWNER_LANGUAGE_REQUIRES_REVIEW',
                                     'unknown_index': index, 'evidence_ids': references,
                                     'instruction': 'Recheck whether these cited passages name the responsible receiving organization. A disclosed responsible organization is known even without a named individual. Do not claim receiving_owner is unknown if that role is already disclosed; keep genuinely missing acceptance conditions separate. Literal wording alone does not establish which party has which role.'})
    try:
        assessed = validate_typed_dates(parsed, facts, evidence, task)
        for check in assessed.get('date_relation_checks', []):
            if check['status'] != 'unconfirmed':
                continue
            report['issues'].append({'code': 'DATE_RELATION_PREMISE_UNCONFIRMED',
                                     'judgment_index': check['judgment_index'], 'reason': check['reason'],
                                     'source_refs': check['evidence_ids'] + check['fact_refs'],
                                     'instruction': 'Recheck the exact cited event, date literal and scope. Use an already retrieved passage that explicitly states the compared event if available; a migration tranche or adjacent milestone is not by itself a project end. Keep the real date question when its premises are present elsewhere in the original evidence. Update the related unknown/action citations consistently; never invent evidence or hide a supported conflict.'})
        report['mechanical_validation_passed'] = not assessed.get('relation_evidence_incomplete', False)
    except ValueError as exc:
        # The error class is enough to focus review; never forward arbitrary source text as instructions.
        report['issues'].append({'code': type(exc).__name__})
    return report


def feedback_prompt(report):
    return '''\nMechanical checks on the previous draft (not a new source or an answer):
''' + dumps(report) + '''
Correct listed defects using only the original tool evidence and original task. Preserve supported
answers; do not add unrelated relations or questions. The checks do not prove semantic correctness.
Coverage groups describe source layout, not predetermined relevance. For a relevant pressure list,
select every supported factor with its actual evidence_id and keep response_refs separate.
An empty evidence_ids list means the item was not retrieved; never invent its text or citation.
Do not bypass a failed check by choosing a weaker label or hiding the same claim in an unknown.
Do not treat ratings, rating changes or approval of a plan as actual pressure. Every claim, unknown
and action must remain within the scoped task. Return the complete corrected original-schema JSON.'''
