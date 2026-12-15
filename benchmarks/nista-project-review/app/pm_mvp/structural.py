"""Keep source values application-owned and model judgments separately grounded."""
import json
import re
from typing import Literal
from pydantic import Field
from .contracts import CASE_NAMES, StrictModel
from .data import NARRATIVES, connect, dumps, sha
from .relation_policy import DateOperand, SEMANTIC_RULES, validate_relations
from .date_assessment import assess_relations

# The three-case live/source/UI checkpoint is recorded in tests/n2-cases.
SCOPE = 'all'
SCHEMA_VERSION = 'source_facts'
RUN_TIMEOUT_SECONDS = 100
LATENCY_TARGET_SECONDS = 30
LATENCY_ACCEPTANCE_SECONDS = 90


class GroundedText(StrictModel):
    text_zh: str = Field(min_length=1, max_length=240)
    evidence_ids: list[str] = Field(max_length=8)
    fact_refs: list[str] = Field(max_length=8)


class Judgment(GroundedText):
    kind: Literal['association', 'conflict', 'gap']


class ModelResult(StrictModel):
    judgments: list[Judgment] = Field(max_length=6)
    unknowns: list[GroundedText] = Field(max_length=5)
    suggested_actions: list[GroundedText] = Field(max_length=5)


# These are source-independent relation labels, not per-project answers. The
# model must choose both the relation and the actual references on every run.
RELATIONS = {
    'related_disclosures': ('association', '所引披露可结合核对其关联；相关性本身不能证明因果关系。'),
    'stated_explanation': ('association', '所引叙述给出了来源自身的原因说明；该说明不能替代独立验证。'),
    'partial_completion_not_total': ('association', '所引已完成事项、范围调整与剩余事项须分别核对；局部完成或范围调整不能单独证明原范围全部完成。'),
    'rating_not_assurance': ('association', '所引交付信心评级不能单独证明风险已经消除或原范围全部完成。'),
    'pressure_and_response': ('association', '所引压力与应对措施可结合核对；披露采取措施，不等于已经证明压力消除。'),
    'date_basis_unconfirmed': ('conflict', '所引日期应按各自原文口径呈现；材料未明确其基准关系时，不能自行选定权威日期。'),
    'authority_mapping_unconfirmed': ('gap', '所引叙述与表格各自标注的评级主体应分别保留；不能替来源补出未披露的对应关系。'),
    'cost_basis_not_comparable': ('gap', '所引金额应保留各自单位及价格口径；未确认可比性前，不能直接计算增减或互相替代。'),
    'handoff_requires_confirmation': ('gap', '所引跨范围交付依赖需要核实承接与完成条件；不能把本项目的安排直接当作接收方承诺。'),
    'not_audit_or_prediction': ('gap', '所引公开披露不能替代独立审计，不能据此认定违规或推断失败概率。'),
    'absence_not_lifecycle_event': ('gap', '年度快照未出现某项记录或字段，不等于相关项目已关闭、已完成或从未存在。'),
}
ASPECTS = {
    'receiving_owner': '所引材料不足以确认接收事项的责任主体。',
    'receiving_deadline': '所引材料不足以确认接收事项的交付时点；不能用本项目的结束日期代替。',
    'receiving_acceptance': '所引材料不足以确认接收事项的验收条件。',
    'baseline_alignment': '无法从所引材料确认相关日期或范围之间的基准对应关系。',
    'authority_mapping': '无法从所引材料确认叙述评级与表格评级的主体或口径对应关系。',
    'mitigation_effectiveness': '所引材料不足以确认应对措施的实际效果。',
    'remaining_milestones': '所引材料不足以确认剩余工作的具体里程碑或完成判定条件。',
    'cost_comparability': '所引材料不足以确认相关金额是否采用可直接比较的计量与价格口径。',
    'independent_validation': '所引材料不足以作出独立审计或失败概率判断。',
}
REQUESTS = {
    'confirm_handoff': '请确认所引交接事项的承接方、交付时点和验收条件，并与本项目安排分别记录。',
    'confirm_baseline': '请确认所引日期或范围的适用基准，以及它们之间的对应关系。',
    'confirm_authority': '请确认所引叙述评级与表格评级的主体对应关系；不要求补填空白可选字段。',
    'verify_mitigation': '请结合所引压力与应对措施，确认措施的实际效果及后续复核依据。',
    'confirm_remaining_work': '请针对所引剩余工作确认里程碑和完成条件；已披露完成的事项单独保留。',
    'confirm_cost_basis': '请确认所引金额的单位、计量范围和价格口径是否可比，核实前不计算增减。',
    'obtain_independent_evidence': '如需作出审计或预测判断，请另行提供适用的独立证据；当前公开披露不能替代。',
}


class SourceLinks(StrictModel):
    evidence_ids: list[str] = Field(max_length=8)
    fact_refs: list[str] = Field(max_length=8)


class TypedJudgment(SourceLinks):
    relation: Literal[tuple(RELATIONS)]


class TypedUnknown(SourceLinks):
    aspect: Literal[tuple(ASPECTS)]


class TypedAction(SourceLinks):
    request: Literal[tuple(REQUESTS)]


class TypedModelResult(StrictModel):
    judgments: list[TypedJudgment] = Field(max_length=3)
    unknowns: list[TypedUnknown] = Field(max_length=3)
    suggested_actions: list[TypedAction] = Field(max_length=2)


class TypedJudgmentOperands(TypedJudgment):
    date_operands: list[DateOperand] = Field(default_factory=list, max_length=2)
    pressure_refs: list[str] = Field(default_factory=list, max_length=8)
    response_refs: list[str] = Field(default_factory=list, max_length=8)


class TypedModelResultOperands(StrictModel):
    judgments: list[TypedJudgmentOperands] = Field(max_length=3)
    unknowns: list[TypedUnknown] = Field(max_length=3)
    suggested_actions: list[TypedAction] = Field(max_length=2)


INSTRUCTION = '''The application, not the model, renders all disclosed facts verbatim from source records.
Your output is ONLY relational judgments, conflicts, evidence gaps and suggested human questions.
Do not restate source facts, numbers, dates, amounts, units, rating values or financial comparisons
in your text_zh. Never translate a source budget/spending/comparison sentence into a new assertion.
Refer to the cited table field or passage instead. The interface displays their exact original values.
Do not spell numbers in Chinese to evade this separation. Avoid project names containing numbers;
use the cited subject. Do not output purported quotations or paraphrases of disclosed facts.

Return exactly judgments, unknowns, suggested_actions. Each element has text_zh, evidence_ids,
fact_refs. Judgments additionally have kind: association, conflict, or gap. All three arrays may be
empty; do not invent an issue to fill them. At most three short judgments, two unknowns and two actions.
Every element, including unknowns and questions, cites its own actual tool references. A proposed gap
must not deny a disclosed fact. A question may request confirmation of an unsupported relationship,
but must not assert that a disclosed fact is missing. Cite each side of a comparison separately.
Table fact_refs only reference table fields returned by get_project_facts; narratives use evidence_ids.
Answer ONLY the scoped task. Do not create a general audit or look for unrelated missing fields.
Describe a useful, specific association, conflict, or limitation in Chinese. Do not retell the source
passage: it is already displayed verbatim. Do not merely tell the reader to read the sources either.
Use as few judgments as needed to answer the task. Empty unknowns/actions are preferred when no
material additional question follows from the task. Missing optional information is not automatically
a project problem, evidence gap, duty to report, or a reason to seek another authority's opinion.
In particular, do not discuss empty rating or start-date fields, demand their completion, or invent
an independent/self-assessed distinction from field labels. Preserve named authorities exactly.
authority_names_in_source_column lists the authorities explicitly named in that narrative's full
source field. An empty list means the narrative does not name an authority, even if its adjacent table
does. Never say that both years name an authority when only one does. Do not deny a named authority
just because a table field is empty. A missing mapping between narrative and table is not a request
to fill a blank or manufacture an audit requirement.
Rating changes do not establish safety or full original-scope completion. Only when relevant to the
task and explicitly present in the cited material, distinguish completed, remaining, planned and
transferred work. Do not introduce transfers or completion boundaries into unrelated cases.
An explicit completion statement establishes that specific disclosed completion. Never claim it is
unknown merely because other work remains or a full audit/acceptance document is unavailable.
An explicit date label is known; only its unexplained relationship to another field may be unknown.
Different date spellings may denote the same date: compare day, month and year, not string spelling.
Reasons explicitly stated in a narrative remain disclosed reasons; do not declare the reason or
direction of a described change unknown merely because no independent validation was supplied.
Questions must address a concrete unanswered part of the task, not generic completeness or control
improvements. Never manufacture a second unknown or action just to fill the available slots.
An apparently different date or cost may use a different scope/basis. Never manufacture equivalence,
comparability, contradictions, financial arithmetic, audit violations or duties to populate blank fields.
The full schema below overrides any older result-shape instructions. Emit only valid JSON.'''

TYPED_INSTRUCTION = '''Use the typed relation contract. Do not write text_zh, prose, quotations or source values.
The application renders exact table values and original passages, with their source identities and
reviewed translations where available. It renders the Chinese relation labels listed below separately.
Your responsibility is to decide which relations, unknown aspects and human questions are actually
supported by the returned evidence and relevant to the original task, then select their exact references.
No relation is preselected. Do not emit every available option. Empty arrays are valid.
Answer only the scoped question. Do not add dates/costs/authority gaps to an unrelated delivery question.
Use at most two judgments when sufficient, and omit unknowns/actions unless they answer a material
unanswered part of the task. Each entry needs its own supporting fact_refs and/or evidence_ids.
Do not cite an unrelated passage merely to satisfy a required reference. Never fabricate IDs.
stated_explanation means the source explicitly provides a reason; related_disclosures does not assert
causality. partial_completion_not_total distinguishes disclosed completion of some work from completion
of the original scope. pressure_and_response requires cited pressure AND mitigation disclosures.
date_basis_unconfirmed requires relevant date sources whose relationship is unexplained; different
spellings of the same date are not a conflict. Never choose an authoritative date yourself.
authority_mapping_unconfirmed only concerns an unexplained mapping between named/unnamed narrative
and table assessments; empty optional fields are not problems or duties to fill. Preserve explicit
authority_names_in_source_column and do not assign an unnamed narrative to an adjacent table authority.
handoff_requires_confirmation and receiving_* unknowns require an actual receiving/transfer dependency
in the cited source. Do not introduce a transfer into cases that do not disclose one.
receiving_owner concerns the responsible receiving organization or party, not a named individual.
When the source names that responsible organization, preserve it as known even if no person is named.
Missing acceptance conditions do not make a disclosed receiving owner or delivery timeframe unknown.
Never classify a specifically disclosed completion, reason, unit, date label or named authority as unknown.
If no available relation accurately answers the task, return no judgment rather than a forced label.
Return only JSON with exactly judgments, unknowns, suggested_actions in the typed schema.
Relation meanings: ''' + dumps({key:value[1] for key,value in RELATIONS.items()}) + '\nUnknown meanings: ' + dumps(ASPECTS) + '\nQuestion meanings: ' + dumps(REQUESTS)

# All live stages use the same constraints.
CURRENT_TYPED_INSTRUCTION = TYPED_INSTRUCTION + '\n' + SEMANTIC_RULES + '''
A delivery-confidence rating alone is not a disclosed resource, schedule, governance or other
underlying pressure. pressure_refs must cite an explicit constraint or difficulty, not only a rating
or rating movement. An approved plan may support response_refs but does not establish an unstated
pressure. If sources give only a rating and a plan, preserve those facts without selecting
pressure_and_response. Do not force a relation when its source-supported premises are absent.'''

# The complete contract is supplied once with the initial schema. Later stages
# keep its authority without repeatedly expanding the same catalogs and rules.
ANSWER_STAGE_INSTRUCTION = '''Follow the original typed JSON schema and source rules already supplied.
Answer only the scoped task from the original tool results. Make one bounded pass through relevant
excerpts, select the smallest sufficient set of supported relations, then emit the JSON. Do not
repeatedly reconsider alternatives or write an analysis essay. Do not call tools or add free prose.
Return exactly judgments, unknowns and suggested_actions. Every entry cites its own actual sources.
Leave unsupported or irrelevant selections out; empty arrays are valid. Keep explicit disclosed
facts intact rather than calling them unknown. The application displays all original values.
For date comparisons retain exact source literals and event roles. For pressures cite actual
constraints, cover relevant enumerated factors, and separately cite responses. A rating alone is
not a pressure. Follow the original contract for every reference and field. Emit only JSON.'''

SOURCE_REVIEW_INSTRUCTION = '''Review the previous selection once against its own cited original
tool results and the original task. The draft is not evidence. Keep supported entries, remove
unsupported or unrelated ones, and correct missing relevant factors. Do not call tools. Return the
complete corrected typed JSON under the original schema, without a critique or explanation.
Do not add a new topic or turn a focused question into a general audit. A supported answer must not
gain unrelated judgments, unknowns or actions during review. pressure_and_response requires
fact_refs=[], actual narrative constraints in pressure_refs, and narrative responses in response_refs;
their union equals evidence_ids. A rating or a plan alone never establishes an underlying pressure.'''


def enabled(records):
    with connect() as db:
        ids = [db.execute('SELECT external_id FROM project_snapshot WHERE record_key=?',
                          (record,)).fetchone() for record in records]
    return bool(ids) and all(row and (SCOPE == 'all' or row[0] in CASE_NAMES) for row in ids)


def enabled_run(run):
    with connect() as db:
        row = db.execute('SELECT allowed_records FROM tool_context WHERE run_id=?', (run,)).fetchone()
    return bool(row) and enabled(json.loads(row[0]))


def validate_judgment_text(text):
    if not any('\u4e00' <= char <= '\u9fff' for char in text):
        raise ValueError('Judgment must contain Chinese text')
    # Reject literal re-generation rather than silently correcting or dropping it.
    if any(char.isdecimal() for char in text) or re.search(
            r'£|\$|€|%|％|(?<![A-Za-z])(?:GREEN|AMBER|RED|GBP|USD|EUR)(?![A-Za-z])|'
            r'绿色|绿灯|转绿|红色|红灯|琥珀色|英镑|美元|欧元|人民币|万元|亿元|'
            r'[零〇一二三四五六七八九十百千万亿两]{2,}(?:年|月|日|个|名|元|镑)', text, re.I):
        raise ValueError('Literal facts belong in application-rendered source fields')
    financial = r'预算|支出|成本|金额|费用|收入|效益|收益'
    comparison = r'低于|高于|少于|多于|减少|增加|下降|上升|增长|超出|节省|削减|下调|上调'
    if re.search(financial, text) and re.search(comparison, text):
        raise ValueError('Financial comparisons must remain verbatim source facts')


def source_items(facts, evidence):
    """Build exact, attributable display items, without translating or calculating."""
    items = []
    for record, snapshot in facts.items():
        for column, value in snapshot['raw_fields'].items():
            if column in NARRATIVES:
                continue
            items.append({'source_kind': 'table', 'fact_ref': record + '::' + column,
                          'record_key': record, 'source_column': column, 'value': value,
                          'value_sha256': sha(value),
                          **{key: snapshot[key] for key in ('report_year', 'source_url',
                                                           'source_revision', 'record_ordinal')}})
    for item in evidence:
        record = item['record_key']
        snapshot = facts.get(record)
        if not snapshot or item['source_column'] not in NARRATIVES:
            raise ValueError('Narrative evidence is outside fetched facts')
        original = snapshot['raw_fields'][item['source_column']]
        if (not item['quote_en'] or item['quote_en'] not in original
                or sha(item['quote_en']) != item['quote_sha256']
                or item.get('evidence_kind') != 'chunk'
                or item['evidence_id'] != sha(dumps([record,item['source_column'],item['quote_en']]))[:32]
                or any(item[key] != snapshot[key] for key in
                       ('report_year', 'source_url', 'source_revision', 'record_ordinal'))):
            raise ValueError('Narrative provenance does not match the original snapshot')
        items.append({'source_kind': 'narrative', 'evidence_id': item['evidence_id'],
                      'record_key': record, 'source_column': item['source_column'],
                      'value': item['quote_en'], 'value_sha256': item['quote_sha256'],
                      # Full-column context is for human checking, not extra model input.
                      'source_column_text': original, 'source_column_sha256': sha(original),
                      **{key: snapshot[key] for key in ('report_year', 'source_url',
                                                       'source_revision', 'record_ordinal')}})
    return items


def validate(parsed, facts, evidence):
    model = ModelResult.model_validate(parsed).model_dump()
    items = source_items(facts, evidence)
    known_evidence = {item['evidence_id'] for item in evidence}
    known_facts = {item['fact_ref'] for item in items if item['source_kind'] == 'table'}
    for key in ('judgments', 'unknowns', 'suggested_actions'):
        for item in model[key]:
            if not item['evidence_ids'] and not item['fact_refs']:
                raise ValueError('Every model judgment and question must cite its own sources')
            if not set(item['evidence_ids']).issubset(known_evidence):
                raise ValueError('Unknown narrative reference')
            if not set(item['fact_refs']).issubset(known_facts):
                raise ValueError('Unknown table reference')
            validate_judgment_text(item['text_zh'])
    # Preserve the existing display/save keys while making the new origin explicit.
    return {'claims': [{'kind': 'needs_confirmation', 'judgment_type': item['kind'],
                        **{key: item[key] for key in ('text_zh', 'evidence_ids', 'fact_refs')}}
                       for item in model['judgments']],
            'unknowns': [item['text_zh'] for item in model['unknowns']],
            'suggested_actions': [item['text_zh'] for item in model['suggested_actions']],
            'unknown_sources': model['unknowns'], 'action_sources': model['suggested_actions'],
            'evidence': evidence, 'source_facts': items, 'fact_record_keys': list(facts),
            'source_manifest_sha256': sha(dumps(items)), 'schema_version': SCHEMA_VERSION,
            'result_origin': 'application_sources_and_model_judgments'}


def validate_saved(result, snapshots):
    if result.get('schema_version') != SCHEMA_VERSION:
        return
    records = result.get('fact_record_keys', [])
    if not records or len(records) != len(set(records)) or any(key not in snapshots for key in records):
        raise ValueError('Saved source scope is invalid')
    items = source_items({key: snapshots[key] for key in records}, result['evidence'])
    if items != result.get('source_facts') or sha(dumps(items)) != result.get('source_manifest_sha256'):
        raise ValueError('Saved source facts differ from the stored originals')
    encoding = result.get('judgment_encoding')
    if encoding in ('model_selected_relations_basic', 'model_selected_relations_operands', 'model_selected_relations_dates', 'model_selected_relations_coverage'):
        facts = {key:snapshots[key] for key in records}
        expected = (validate_typed_coverage(result['model_selection'], facts, result['evidence'], result['relation_task'])
                    if encoding == 'model_selected_relations_coverage' else
                    validate_typed_dates(result['model_selection'], facts, result['evidence'], result['relation_task'])
                    if encoding == 'model_selected_relations_dates' else
                    validate_typed_operands(result['model_selection'], facts, result['evidence'], result['relation_task'])
                    if encoding == 'model_selected_relations_operands' else
                    validate_typed(result['model_selection'], facts, result['evidence']))
        expected['unknowns'].extend(result.get('availability_notes',[]))
        for key in ('claims','unknowns','suggested_actions','unknown_sources','action_sources'):
            if expected[key]!=result.get(key):
                raise ValueError('Saved relation rendering differs from the model selection')
        if encoding in ('model_selected_relations_dates', 'model_selected_relations_coverage'):
            for key in ('date_relation_checks', 'baseline_relation_checks', 'relation_evidence_incomplete', 'coverage_groups'):
                if expected[key] != result.get(key):
                    raise ValueError('Saved relation assessment differs from the stored originals')
        if encoding == 'model_selected_relations_coverage':
            for key in ('application_selection', 'selection_modified_by_application', 'selection_modifications',
                        'coverage_checks', 'application_notices'):
                if expected[key] != result.get(key):
                    raise ValueError('Saved application assessment differs from the stored originals')


def validate_typed(parsed, facts, evidence):
    selected=TypedModelResult.model_validate(parsed).model_dump()
    expanded={'judgments':[], 'unknowns':[], 'suggested_actions':[]}
    for item in selected['judgments']:
        kind,text=RELATIONS[item['relation']]
        expanded['judgments'].append({'kind':kind,'text_zh':text,
            'evidence_ids':item['evidence_ids'],'fact_refs':item['fact_refs']})
    for item in selected['unknowns']:
        expanded['unknowns'].append({'text_zh':ASPECTS[item['aspect']],
            'evidence_ids':item['evidence_ids'],'fact_refs':item['fact_refs']})
    for item in selected['suggested_actions']:
        expanded['suggested_actions'].append({'text_zh':REQUESTS[item['request']],
            'evidence_ids':item['evidence_ids'],'fact_refs':item['fact_refs']})
    result=validate(expanded,facts,evidence)
    result.update(judgment_encoding='model_selected_relations_basic',model_selection=selected)
    return result


def validate_typed_operands(parsed, facts, evidence, task):
    selected = TypedModelResultOperands.model_validate(parsed).model_dump()
    plain = {**selected, 'judgments': [{k: v for k, v in item.items()
              if k not in ('date_operands', 'pressure_refs', 'response_refs')}
              for item in selected['judgments']]}
    result = validate_typed(plain, facts, evidence)
    groups = validate_relations(selected, facts, evidence, task)
    result.update(judgment_encoding='model_selected_relations_operands', model_selection=selected,
                  relation_task=task, coverage_groups=groups)
    return result


def validate_typed_dates(parsed, facts, evidence, task):
    return _validate_typed_assessed(parsed, facts, evidence, task, require_complete=True)


def _validate_typed_assessed(parsed, facts, evidence, task, *, require_complete):
    selected = TypedModelResultOperands.model_validate(parsed).model_dump()
    plain = {**selected, 'judgments': [{k: v for k, v in item.items()
              if k not in ('date_operands', 'pressure_refs', 'response_refs')}
              for item in selected['judgments']]}
    # Validate every original source and citation before assessing individual relations.
    result = validate_typed(plain, facts, evidence)
    checks, baseline, groups = assess_relations(selected, facts, evidence, task, require_complete=require_complete)
    for check in checks:
        if check['status'] == 'unconfirmed':
            claim = result['claims'][check['judgment_index']]
            claim.update(judgment_type='gap', text_zh=check['message_zh'])
    for check in baseline:
        key, index = check['collection'], check['index']
        result[key][index] = check['message_zh']
        result['unknown_sources' if key == 'unknowns' else 'action_sources'][index]['text_zh'] = check['message_zh']
    result.update(judgment_encoding='model_selected_relations_dates', model_selection=selected,
                  relation_task=task, date_relation_checks=checks, baseline_relation_checks=baseline,
                  relation_evidence_incomplete=bool(baseline or any(x['status'] == 'unconfirmed' for x in checks)),
                  coverage_groups=groups)
    return result


def validate_typed_coverage(parsed, facts, evidence, task):
    from .pressure_coverage import normalize_pressure_refs, assess_coverage

    original = TypedModelResultOperands.model_validate(parsed).model_dump()
    plain = {**original, 'judgments': [{k: v for k, v in item.items()
              if k not in ('date_operands', 'pressure_refs', 'response_refs')}
              for item in original['judgments']]}
    # Invalid citations must not disappear through the authorized normalization step.
    validate_typed(plain, facts, evidence)
    selected, changes = normalize_pressure_refs(original)
    result = _validate_typed_assessed(selected, facts, evidence, task, require_complete=False)
    coverage = assess_coverage(selected, result['coverage_groups'], task)
    incomplete = [check for check in coverage if check['status'] == 'insufficient_evidence']
    notices = [change['message_zh'] for change in changes] + [check['message_zh'] for check in incomplete]
    result.update(judgment_encoding='model_selected_relations_coverage', model_selection=original,
                  application_selection=selected, selection_modified_by_application=bool(changes),
                  selection_modifications=changes, coverage_checks=coverage, application_notices=notices,
                  relation_evidence_incomplete=result['relation_evidence_incomplete'] or bool(incomplete))
    return result
