"""Expose deterministic selection corrections and incomplete enumerations without inventing answers."""
import copy
from .relation_policy import explicit_pressure_task


def normalize_pressure_refs(selected):
    """Call only after all original references pass provenance validation."""
    normalized = copy.deepcopy(selected)
    changes = []
    for index, item in enumerate(normalized['judgments']):
        if item['relation'] != 'pressure_and_response':
            continue
        for ref in item['fact_refs']:
            column = ref.partition('::')[2]
            rating = 'Delivery Confidence Assessment' in column
            changes.append({'judgment_index': index, 'removed_fact_ref': ref,
                            'reason': 'pressure_requires_narrative_evidence',
                            'message_zh': '程序删去了一条评级引用。' if rating else '程序删去了一条表格字段引用。'})
        item['fact_refs'] = []
    return normalized, changes


def assess_coverage(selected, groups, task):
    pressures = {ref for item in selected['judgments'] if item['relation'] == 'pressure_and_response'
                 for ref in item['pressure_refs']}
    checks = []
    for group in groups:
        matched = [bool(pressures.intersection(item['evidence_ids'])) for item in group['items']]
        if not (any(matched) or (explicit_pressure_task(task) and group['pressure_terms_present'])):
            continue
        total, count = len(matched), sum(matched)
        checks.append({'group_id': group['group_id'], 'record_key': group['record_key'],
                       'source_column': group['source_column'], 'source_item_count': total,
                       'checked_item_count': count, 'status': 'complete' if count == total else 'insufficient_evidence',
                       'items': [{'item_sha256': item['item_sha256'], 'evidence_ids': item['evidence_ids'],
                                  'checked': present} for item, present in zip(group['items'], matched)],
                       'message_zh': f'原文列举 {total} 项，本次核对到 {count} 项。'})
    return checks
