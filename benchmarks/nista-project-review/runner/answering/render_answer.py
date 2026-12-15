"""Render the application's structured result as the plain text a judge reads.

The workbench displays one result with these parts: the original disclosures (table values, quoted passages and the complete
original field of each passage), date checks, program notes, the model's judgments with their sources, unknowns and suggested
questions. The judges grade that whole display, so this module writes every part that the workbench shows, in the same order,
without adding or removing content. Chinese text is left in Chinese.
"""
from __future__ import annotations


def _quote(text: str) -> list[str]:
    return ['> ' + line for line in (text or '').splitlines() or ['']]


def render(result: dict) -> str:
    lines: list[str] = []
    facts = result.get('source_facts') or []
    by_ref = {f['fact_ref']: f for f in facts if f.get('fact_ref')}
    by_evidence = {e['evidence_id']: e for e in result.get('evidence') or []}

    records = list(dict.fromkeys(f['record_key'] for f in facts))
    if records:
        lines.append('## Original disclosures (unchanged)')
    for record in records:
        items = [f for f in facts if f['record_key'] == record]
        first = items[0]
        lines.append(f"### {first['report_year']} snapshot, source data row {first['record_ordinal']}")
        lines.append('Table values:')
        for f in items:
            if f['source_kind'] == 'table':
                lines.append(f"- {f['source_column']}: {f['value'] if f['value'] != '' else '(empty in the original, not disclosed)'}")
        for f in items:
            if f['source_kind'] == 'narrative':
                lines.append(f"Quoted passage, {f['source_column']}:")
                lines += _quote(f['value'])
                lines.append('Complete original field:')
                lines += _quote(f.get('source_column_text', ''))

    checks = result.get('date_relation_checks') or []
    if checks:
        lines.append('## Date checks')
    for check in checks:
        lines.append('- ' + check.get('message_zh', ''))
        for operand in check.get('operands', []):
            parsed = operand.get('parsed', {})
            source = next((f for f in facts if operand.get('source_ref') in (f.get('evidence_id'), f.get('fact_ref'))), {})
            note = 'parsed' if parsed.get('status') == 'parsed' else 'kept as written (not reliably parsed)'
            confirmed = 'confirmed as the end date of the cited project' if operand.get('premise_status') == 'confirmed' else 'event or date basis not confirmed'
            lines.append(f"  {source.get('report_year', '')} {source.get('source_column', 'cited source')}: {parsed.get('raw')} ({note}; {confirmed})")

    notices = result.get('application_notices') or []
    if notices:
        lines.append('## Program notes')
        lines += ['- ' + text for text in notices]

    claims = result.get('claims') or []
    if claims:
        lines.append('## Judgments selected by the agent')
    for claim in claims:
        lines.append(f"- [{claim.get('judgment_type') or claim.get('kind')}] {claim['text_zh']}")
        for identifier in claim.get('evidence_ids', []):
            e = by_evidence.get(identifier)
            if e:
                lines.append(f"  source passage, {e['report_year']} {e['source_column']}: {e['quote_en']}")
        for ref in claim.get('fact_refs', []):
            f = by_ref.get(ref)
            if f:
                lines.append(f"  source table value, {f['report_year']} {f['source_column']}: {f['value'] if f['value'] != '' else '(empty in the original, not disclosed)'}")

    for title, key in (('Unknowns', 'unknowns'), ('Suggested questions', 'suggested_actions')):
        values = result.get(key) or []
        if values:
            lines.append(f'## {title}')
            lines += ['- ' + text for text in values]
    return '\n'.join(lines) + '\n'


def render_packet(packet: dict) -> str:
    """The text a judge receives for one packet: the rendered result, or a status line when no result was produced."""
    state = packet.get('result', {}).get('state')
    result = packet.get('result', {}).get('result')
    if isinstance(result, dict) and result.get('claims') is not None:
        return render(result)
    code = packet.get('result', {}).get('error_code') or state or 'no_result'
    return f'[No final answer was produced. Status: {code}]\n'


def answer_text(packet: dict) -> str:
    """The text graded for one answer packet of either arm."""
    if packet.get('arm') == 'cortrix':
        return render_packet(packet)
    return packet['answer'] if packet.get('answer') else '[No final answer was produced. Status: ' + (', '.join(packet.get('deferred') or ['no_result'])) + ']\n'
