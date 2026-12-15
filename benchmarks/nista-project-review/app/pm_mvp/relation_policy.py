"""Validate explicit relation premises without synthesizing project answers."""
import calendar
import datetime
import re
from typing import Literal
from pydantic import Field
from .contracts import StrictModel
from .data import sha


SEMANTIC_RULES = '''An ambiguous slash expression may be a reporting period, not an end date.
Never expand a reporting period into a completion date or infer a conflict from it.
Cover all directly relevant enumerated factors; do not replace missing factors with a broad label.
Every relation, unknown and question needs a true source-supported premise. The draft is not evidence.
For date_basis_unconfirmed, supply exactly two date_operands with source_ref, exact date_text and
event_role. source_ref is a cited evidence_id or fact_ref. Both must be explicit project_end dates
for the same snapshot, with non-overlapping calendar ranges. Preserve a source month/year's
precision; never invent its day. A current date explicitly changed from an old date may be
compared with the table, but the earlier date is not the current narrative end. Different snapshots, scenarios, extensions,
activities, or reporting periods are not contradictory project-end dates. Do not select a date
relation or baseline question when these premises are absent. Same dates in different spellings agree.
For pressure_and_response, pressure_refs and response_refs separately name the cited evidence_ids.
Their union must equal the judgment evidence_ids; no fact_refs for this relation. Include all retrieved
items in every relevant coverage_group, not only representative items. Groups describe source layout,
not predetermined relevance or answers. Do not select unrelated groups or call all source text pressure.
Date operands and pressure/response refs are empty for other relations. Empty judgments do not satisfy
a request for disclosed pressures when relevant enumerated pressures were retrieved.
Unknown baseline_alignment or action confirm_baseline must cite the supported date comparison's two
premises, not merely reuse an ambiguous source. Never hide an unsupported conflict by relabeling it.
Keep the four tools and three provider-request limit. Do not invent references, facts or dates.'''


class UnsupportedRelation(ValueError):
    pass


class IncompleteAnswer(ValueError):
    pass


class DateOperand(StrictModel):
    source_ref: str = Field(min_length=1, max_length=200)
    date_text: str = Field(min_length=1, max_length=80)
    event_role: Literal['project_end', 'extension_end', 'milestone', 'reporting_period', 'unresolved']


def calendar_value(text):
    """Preserve date precision as an interval rather than inventing an exact day."""
    for pattern in ('%d/%m/%Y', '%d-%m-%Y', '%Y-%m-%d', '%d %B %Y', '%d %b %Y'):
        try:
            value = datetime.datetime.strptime(text.strip(), pattern).date()
            return value, value
        except ValueError:
            continue
    for pattern in ('%B %Y', '%b %Y'):
        try:
            value = datetime.datetime.strptime(text.strip(), pattern).date()
            return value, value.replace(day=calendar.monthrange(value.year, value.month)[1])
        except ValueError:
            continue
    raise UnsupportedRelation('A date comparison requires explicit calendar dates or named months')


def date_premises(operands, item, facts, evidence):
    if len(operands) != 2:
        raise UnsupportedRelation('A date relation requires two explicit premises')
    refs = set(item['evidence_ids'] + item['fact_refs'])
    by_id = {e['evidence_id']: e for e in evidence}
    values, records = [], []
    for operand in operands:
        ref, literal = operand['source_ref'], operand['date_text']
        if ref not in refs or operand['event_role'] != 'project_end':
            raise UnsupportedRelation('Date event roles or references do not support a conflict')
        if ref in by_id:
            source = by_id[ref]
            quote = source['quote_en']
            if literal not in quote or quote.count(literal) != 1:
                raise UnsupportedRelation('Date literal is not an unambiguous cited source span')
            start = quote.index(literal)
            prefix = quote[max(0, start - 130):start]
            clause = re.split(r'[.;\n]', prefix)[-1]
            if re.search(r'\b(?:extension|milestone|phase|scenario|option|activity|funding|contract)\b', clause, re.I):
                raise UnsupportedRelation('A different event or scenario is not a project end premise')
            # A date must be attached to an explicit end/completion label, not a distant event.
            direct = re.search(r'(?:\b(?:end|completion)[ -]date|\b(?:complete|finish|end)(?:s|d)?\s+(?:on|by))'
                             r'\s*(?:(?:is|was|of|currently|planned|set|for|at|to|the|now|scheduled)\s+){0,6}$',
                             prefix, re.I)
            moved = re.search(r'\b(?:project|programme|program)(?:\x27s)?\s+end[ -]date\b'
                              r'[^.;\n]*\b(?:increased|changed|moved|revised|extended)\s+from\s+'
                              r'[^.;\n]+\s+to\s*$', clause, re.I)
            if not direct and not moved:
                raise UnsupportedRelation('Narrative date is not explicitly labeled as a project end')
            records.append(source['record_key'])
        else:
            if '::' not in ref:
                raise UnsupportedRelation('Unknown date premise')
            record, column = ref.split('::', 1)
            if record not in facts or column != 'End Date':
                raise UnsupportedRelation('Table date is not a project end field')
            raw = facts[record]['raw_fields'].get(column, '')
            if raw.strip() != literal:
                raise UnsupportedRelation('A scenario or ambiguous table date is not a single end date')
            records.append(record)
        values.append(calendar_value(literal))
    if records[0] != records[1] or max(values[0][0], values[1][0]) <= min(values[0][1], values[1][1]):
        raise UnsupportedRelation('Different snapshots or overlapping date ranges do not establish a conflict')


def coverage_groups(facts, evidence):
    """Describe source enumerations and their retrieved references, without assigning relevance."""
    groups = []
    for record, fact in facts.items():
        columns = {e['source_column'] for e in evidence if e['record_key'] == record}
        for column in columns:
            raw = fact['raw_fields'].get(column, '')
            pattern = r'([^\n:]{1,180}(?:include|including|following|factors|pressures|challenges|risks)[^\n:]*):[ \t]*\n+([^\n]+(?:\n(?!\s*\n)[^\n]+)*)'
            for match in re.finditer(pattern, raw, re.I):
                body = match.group(2)
                pieces = re.split(r';\s*(?:and\s+)?|\n', body)
                parts = [re.sub(r'^\s*(?:[-*•]|\d+[.)])\s*', '', x).strip().rstrip('.;').strip() for x in pieces]
                parts = [x for x in parts if len(x) >= 15 and x.lower() != 'and']
                if len(parts) < 2:
                    continue
                items = []
                for text in parts:
                    refs = sorted({e['evidence_id'] for e in evidence if e['record_key'] == record
                                   and e['source_column'] == column and text in e['quote_en']})
                    items.append({'item_sha256': sha(text), 'evidence_ids': refs})
                if any(x['evidence_ids'] for x in items):
                    groups.append({'group_id': sha(record + column + match.group(0))[:24],
                                   'record_key': record, 'source_column': column, 'items': items,
                                   'pressure_terms_present': bool(re.search(r'pressure|risk|challenge|capacity|governance|decision-making', body, re.I))})
    return groups


def explicit_pressure_task(task):
    return bool(re.search(r'pressures?|capacity|governance', task, re.I))


def validate_relations(selected, facts, evidence, task, *, require_complete=True):
    by_id = {e['evidence_id']: e for e in evidence}
    groups = coverage_groups(facts, evidence)
    date_refs = set()
    pressure_refs = set()
    for item in selected['judgments']:
        operands = item['date_operands']
        if item['relation'] == 'date_basis_unconfirmed':
            date_premises(operands, item, facts, evidence)
            date_refs.update(x['source_ref'] for x in operands)
        elif operands:
            raise UnsupportedRelation('Date operands belong only to a date comparison')
        if item['relation'] == 'pressure_and_response':
            pressures, responses = set(item['pressure_refs']), set(item['response_refs'])
            if not pressures or not responses or item['fact_refs']:
                raise UnsupportedRelation('Pressure and response must have separate narrative support')
            if pressures | responses != set(item['evidence_ids']) or not (pressures | responses) <= by_id.keys():
                raise UnsupportedRelation('Pressure and response references do not match the judgment')
            pressure_refs.update(pressures)
        elif item['pressure_refs'] or item['response_refs']:
            raise UnsupportedRelation('Pressure roles belong only to a pressure relation')
    for key, field, value in [('unknowns', 'aspect', 'baseline_alignment'),
                              ('suggested_actions', 'request', 'confirm_baseline')]:
        for item in selected[key]:
            if item[field] == value and (not date_refs or not date_refs <= set(item['evidence_ids'] + item['fact_refs'])):
                raise UnsupportedRelation('Baseline questions require the same supported date premises')
    pressure_task = explicit_pressure_task(task)
    for group in groups:
        related = any(pressure_refs.intersection(x['evidence_ids']) for x in group['items'])
        required = related or (pressure_task and group['pressure_terms_present'])
        if require_complete and required and any(not pressure_refs.intersection(x['evidence_ids']) for x in group['items']):
            raise IncompleteAnswer('Relevant enumerated source factors are missing from the answer')
    return groups
