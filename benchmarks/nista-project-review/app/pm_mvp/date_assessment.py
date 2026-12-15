"""Assess date relations independently while preserving attributable partial answers."""
import datetime
import re
from .relation_policy import UnsupportedRelation, calendar_value, validate_relations


DATE_RULE = 'report_year_start_centered_100_year_window'
REASONS = {
    'missing_operands': '未提供两个可核对的日期前提，不能确认日期关系。',
    'event_unconfirmed': '所引日期的事件或适用范围未确认，不能据此认定项目结束日期冲突。',
    'ambiguous_span': '所引日期在原文中的位置或口径不唯一，不能确认日期关系。',
    'unparsed_date': '所引日期写法无法可靠解析，日期关系仍未确认。',
    'overlapping_dates': '所引日期相同或精度区间重叠，未建立日期冲突。',
    'different_snapshots': '所引日期来自不同年度快照，应分别对照，不构成同一快照内的日期冲突。',
    'baseline_unconfirmed': '尚未建立可支持该问题的日期关系；不能预设存在基准冲突。',
}


def parse_date(raw, report_year):
    """Resolve short years explicitly within a recorded snapshot-relative century."""
    result = {'raw': raw, 'status': 'unparsed', 'precision': None,
              'start_iso': None, 'end_iso': None, 'century_rule': None,
              'anchor_year': None, 'year_window': None}
    literal = raw.strip()
    short = re.fullmatch(r'(\d{1,2})[/-](\d{1,2})[/-](\d{2})', literal)
    try:
        if short:
            anchor_match = re.fullmatch(r'(\d{4})-\d{2,4}', report_year or '')
            result['century_rule'] = DATE_RULE
            if not anchor_match:
                return result
            anchor = int(anchor_match[1])
            lower, upper = anchor - 50, anchor + 49
            day, month, year = map(int, short.groups())
            year = lower + (year - lower) % 100
            result.update(anchor_year=anchor, year_window=[lower, upper])
            start = end = datetime.date(year, month, day)
        else:
            start, end = calendar_value(literal)
        result.update(status='parsed', precision='day' if start == end else 'month',
                      start_iso=start.isoformat(), end_iso=end.isoformat())
    except (ValueError, UnsupportedRelation):
        pass
    return result


def narrative_end(quote, literal):
    """Require a local positive end/completion statement; a date alone is not an event."""
    if quote.count(literal) != 1:
        return 'ambiguous_span'
    prefix = quote[:quote.index(literal)]
    clause = re.split(r'[.;\n]', prefix)[-1]
    if re.search(r'\b(?:extensions?|milestones?|phases?|scenarios?|options?|activit(?:y|ies)|funding|contracts?|workstreams?|deliverables?|procurement|reporting\s+periods?)\b', clause, re.I):
        return 'event_unconfirmed'
    if re.search(r"\b(?:not|never|no|unlikely|cannot|can't|won't|wouldn't|isn't|wasn't|hasn't|haven't|didn't|doesn't|don't)\b", clause, re.I):
        return 'event_unconfirmed'
    direct = re.search(
        r'(?:\b(?:end|completion)[ -]date|\b(?:finish|finished|finishes|complete|completed|completes|end|ends|ended)(?:\s+(?:on|by|in))?)'
        r'\s*(?:(?:is|was|of|currently|planned|set|for|at|to|the|now|scheduled)\s+){0,6}$', clause, re.I)
    moved = re.search(r'\b(?:project|programme|program)(?:\x27s)?\s+end[ -]date\b'
                      r'[^.;\n]*\b(?:increased|changed|moved|revised|extended)\s+from\s+'
                      r'[^.;\n]+\s+to\s*$', clause, re.I)
    if direct and not re.search(r'\b(?:end|completion)[ -]date\b', direct[0], re.I):
        if not re.search(r'\b(?:project|programme|program)\b', clause[:direct.start()], re.I):
            direct = None
    return None if direct or moved else 'event_unconfirmed'


def assess_date(item, facts, evidence):
    refs = set(item['evidence_ids'] + item['fact_refs'])
    by_id = {source['evidence_id']: source for source in evidence}
    checks = []
    reason = 'missing_operands' if len(item['date_operands']) != 2 else None
    for operand in item['date_operands']:
        ref, literal = operand['source_ref'], operand['date_text']
        if ref not in refs:
            raise ValueError('Date operand is not among its cited references')
        problem = None
        if ref in by_id:
            source = by_id[ref]
            record = source['record_key']
            if not literal.strip() or literal not in source['quote_en']:
                raise ValueError('Date literal is absent from the cited original')
            problem = narrative_end(source['quote_en'], literal)
        else:
            record, separator, column = ref.partition('::')
            if not separator or record not in facts or column not in facts[record]['raw_fields']:
                raise ValueError('Unknown date source reference')
            raw = facts[record]['raw_fields'][column]
            if not literal.strip() or literal not in raw:
                raise ValueError('Date literal is absent from the cited table field')
            if column != 'End Date':
                problem = 'event_unconfirmed'
            elif raw.strip() != literal:
                problem = 'ambiguous_span'
        if operand['event_role'] != 'project_end':
            problem = 'event_unconfirmed'
        parsed = parse_date(literal, facts[record].get('report_year'))
        if parsed['status'] != 'parsed':
            problem = problem or 'unparsed_date'
        checks.append({**operand, 'record_key': record, 'parsed': parsed,
                       'premise_status': 'unconfirmed' if problem else 'confirmed', 'reason': problem})
        reason = reason or problem
    if not reason:
        left, right = checks
        if left['record_key'] != right['record_key']:
            reason = 'different_snapshots'
        elif max(x['parsed']['start_iso'] for x in checks) <= min(x['parsed']['end_iso'] for x in checks):
            reason = 'overlapping_dates'
    return {'status': 'unconfirmed' if reason else 'conflict_supported', 'reason': reason,
            'message_zh': REASONS[reason] if reason else '同一快照所引项目结束日期的区间不重叠；适用基准仍需核对。',
            'operands': checks, 'evidence_ids': item['evidence_ids'], 'fact_refs': item['fact_refs']}


def assess_relations(selected, facts, evidence, task, *, require_complete=True):
    # Preserve the previous pressure coverage contract without requiring invalid dates to fail the run.
    remaining = {**selected,
                 'judgments': [x for x in selected['judgments'] if x['relation'] != 'date_basis_unconfirmed'],
                 'unknowns': [x for x in selected['unknowns'] if x['aspect'] != 'baseline_alignment'],
                 'suggested_actions': [x for x in selected['suggested_actions'] if x['request'] != 'confirm_baseline']}
    groups = validate_relations(remaining, facts, evidence, task, require_complete=require_complete)
    checks = [dict(assess_date(item, facts, evidence), judgment_index=index)
              for index, item in enumerate(selected['judgments']) if item['relation'] == 'date_basis_unconfirmed']
    supported = [{operand['source_ref'] for operand in check['operands']}
                 for check in checks if check['status'] == 'conflict_supported']
    baseline_checks = []
    for key, field, value in [('unknowns', 'aspect', 'baseline_alignment'),
                               ('suggested_actions', 'request', 'confirm_baseline')]:
        for index, item in enumerate(selected[key]):
            if item[field] != value:
                continue
            refs = set(item['evidence_ids'] + item['fact_refs'])
            if not any(premises <= refs for premises in supported):
                baseline_checks.append({'collection': key, 'index': index, 'status': 'unconfirmed',
                                        'message_zh': REASONS['baseline_unconfirmed']})
    return checks, baseline_checks, groups
