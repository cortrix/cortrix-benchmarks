"""One independently terminable DSH session per application run."""
import json
import os
import sys
import time
from pathlib import Path
from deepseek_harness import DeepSeekHarness
from .contracts import SYSTEM_RULES,QUESTIONS,ReviewResult
from .data import DATA,connect,dumps,sha,NARRATIVES
from .response_format import parse_response
from .money import validate_money
from .evidence_policy import is_exemption_notice,withheld_evidence_result
from . import trace
from . import structural
from .settings import APP_URL,CODE_DIR,PROXY_URL
from .relation_policy import IncompleteAnswer, UnsupportedRelation

REVIEW_INSTRUCTION='''Review your draft against the original tool results in this same session.
Do not call tools. The draft is not evidence. Return the complete corrected JSON, not a critique or diff.
Check every clause in claims, unknowns and suggested_actions against its exact source year and subject.
Copy dates, numbers, currencies and references accurately from the tools; never rely on draft spelling.
An unknown must not deny an explicit source statement. Distinguish a disclosed reason for a schedule
change from an undisclosed allocation of contingency, and an explicit date label from its unexplained
relationship to another field. Preserve completed, planned, remaining and transferred scope separately.
Each claim's own references must support all its clauses. Preserve named rating authorities and avoid
linking unnamed narrative assessments to a table authority. Retain all directly relevant disclosed
factors, remove unsupported additions, and keep questions within the original task. Empty arrays are valid.
Use the original JSON schema exactly. Check every delimiter and emit only the corrected JSON.'''


def reviewed_response(harness,prompt,run,started,review_instruction=REVIEW_INSTRUCTION,review_feedback=None):
    stages=[]
    for phase,message in (('draft',prompt),('source_review',review_instruction)):
        if phase == 'source_review' and review_feedback is not None:
            message += review_feedback(response.final_response)
        response=harness.run(message,session_id=run)
        stages.append({'phase':phase,'session_id':response.session_id,'finish_reason':response.finish_reason,
            'duration_ms':round((time.monotonic()-started)*1000),'events':response.events,
            'final_response':response.final_response})
        # Preserve the unmodified draft even when the final review fails or times out.
        (DATA.parent/'evidence'/('run-'+run+'.json')).write_text(dumps({
            'run_id':run,'session_id':response.session_id,'finish_reason':response.finish_reason,
            'duration_ms':stages[-1]['duration_ms'],'events':[event for stage in stages for event in stage['events']],
            'final_response':response.final_response,'stages':stages,
            'source_review_completed':phase=='source_review' and response.finish_reason=='completed' and response.session_id==run}))
        if response.session_id!=run:raise SourceMismatch('Harness session identity changed')
        if response.finish_reason!='completed':
            raise RuntimeError('DSH_RUN_'+str(response.finish_reason).upper().replace('-','_'))
    return response


class SourceMismatch(ValueError):
    pass


def structural_sources(run, allowed):
    with connect() as db:
        evidence=[json.loads(row['payload']) for row in db.execute(
            'SELECT payload FROM run_evidence WHERE run_id=? ORDER BY evidence_id',(run,))]
        fetched=[row[0] for row in db.execute(
            'SELECT record_key FROM run_facts WHERE run_id=? ORDER BY record_key',(run,))]
        if not fetched or any(record not in allowed for record in fetched):
            raise SourceMismatch('Fetched facts are outside the allowed scope')
        snapshots={}
        for record in fetched:
            row=db.execute('SELECT * FROM project_snapshot WHERE record_key=?',(record,)).fetchone()
            snapshots[record]={'raw_fields':json.loads(row['raw_row_json']),
                **{key:row[key] for key in ('report_year','source_url','source_revision','record_ordinal')}}
    return snapshots,evidence


def draft_review_feedback(text, run, allowed, task):
    from .selection_feedback import review_feedback, feedback_prompt
    snapshots,evidence=structural_sources(run,allowed)
    try:
        if not isinstance(text,str):
            raise TypeError('Draft response is not text')
        parsed,_=parse_response(text)
    except (ValueError,TypeError):
        parsed=None
    report=review_feedback(parsed,snapshots,evidence,task)
    (DATA.parent/'evidence'/('selection-feedback-'+run+'.json')).write_text(dumps({
        'run_id':run,'draft_sha256':sha(text if isinstance(text,str) else dumps(text)),'feedback':report,'added_model_requests':0,
        'selection_modified_by_application':False}))
    return feedback_prompt(report)


def failure_code(exc,run):
    if isinstance(exc,IncompleteAnswer):return 'ANSWER_INCOMPLETE'
    if isinstance(exc,UnsupportedRelation):return 'RELATION_UNSUPPORTED'
    if isinstance(exc,SourceMismatch):return 'SOURCE_MISMATCH'
    # Only persisted, typed failures from this run may refine opaque SDK errors.
    try:
        failure=trace.latest_failure(run,'llm')
        if failure in {'LLM_TIMEOUT','MODEL_UNAVAILABLE','MODEL_ROUND_LIMIT','BUDGET_EXCEEDED'}:return failure
        with connect() as db:
            denied=db.execute("SELECT error FROM tool_events WHERE run_id=? AND error IN ('TOOL_DENIED','TOOL_BUDGET_EXCEEDED','CORE_UNAVAILABLE','INGEST_INCOMPLETE','PARTIAL_YEAR_COVERAGE') ORDER BY created_at DESC LIMIT 1",(run,)).fetchone()
        if denied:return denied[0]
    except Exception:
        pass
    if str(exc) in {'TOOL_DENIED','TOOL_BUDGET_EXCEEDED','DSH_RUN_ERROR','DSH_RUN_MAX_TOKENS'}:return str(exc)
    if str(exc)=='DSH_RUN_INTERRUPTED':return 'AGENT_INTERRUPTED'
    if isinstance(exc,ValueError) or type(exc).__name__ in ('ValidationError','JSONDecodeError'):return 'INVALID_AGENT_OUTPUT'
    return 'AGENT_UNAVAILABLE'


def validate_result(text,run,allowed,structural_output=False,task=''):
    parsed,fixup=parse_response(text)
    if structural_output:
        snapshots,evidence=structural_sources(run,allowed)
        try:result=structural.validate_typed_coverage(parsed,snapshots,evidence,task)
        except (IncompleteAnswer,UnsupportedRelation):raise
        except ValueError as exc:raise SourceMismatch(str(exc)) from None
        if fixup:
            (DATA.parent/'evidence'/('format-fixup-'+run+'.json')).write_text(dumps({
                'run_id':run,'original_sha256':sha(text),'parsed_sha256':sha(dumps(parsed)),
                'fixup':fixup,'added_model_calls':0,'semantic_or_source_changes':False}))
        return result
    result=ReviewResult.model_validate(parsed).model_dump()
    with connect() as db:
        evidence={r['evidence_id']:json.loads(r['payload']) for r in db.execute('SELECT * FROM run_evidence WHERE run_id=?',(run,))}
        facts={r:json.loads(db.execute('SELECT raw_row_json FROM project_snapshot WHERE record_key=?',(r,)).fetchone()[0]) for r in allowed}
    for item in evidence.values():
        if item['record_key'] not in allowed or item['quote_en'] not in facts[item['record_key']][item['source_column']] or sha(item['quote_en'])!=item['quote_sha256']:
            raise SourceMismatch('Evidence provenance validation failed')
    for claim in result['claims']:
        if not claim['evidence_ids'] and not claim['fact_refs']:
            raise SourceMismatch('Claim has no source references')
        if any(key not in evidence for key in claim['evidence_ids']):
            raise SourceMismatch('Claim references unknown evidence')
        cited_facts={}
        for ref in claim['fact_refs']:
            record,sep,column=ref.partition('::')
            if not sep or record not in facts or column not in facts[record] or column in NARRATIVES:
                raise SourceMismatch('Claim references an unauthorized fact')
            cited_facts[ref]=facts[record][column]
        try:validate_money(claim['text_zh'],[evidence[key]['quote_en'] for key in claim['evidence_ids']],cited_facts)
        except ValueError as exc:raise SourceMismatch(str(exc)) from None
        if not any('\u4e00'<=char<='\u9fff' for char in claim['text_zh']):
            raise ValueError('Visible claim is not Chinese')
    for key in ('unknowns','suggested_actions'):
        if any(len(text)>240 or not any('\u4e00'<=char<='\u9fff' for char in text) for text in result[key]):
            raise ValueError('Visible action or unknown is invalid')
        for text in result[key]:
            try:validate_money(text,[item['quote_en'] for item in evidence.values()],
                {record+'::'+column:value for record,raw in facts.items() for column,value in raw.items()})
            except ValueError as exc:raise SourceMismatch(str(exc)) from None
    result['evidence']=list(evidence.values())
    if fixup:
        (DATA.parent/'evidence'/('format-fixup-'+run+'.json')).write_text(dumps({
            'run_id':run,'original_sha256':sha(text),'parsed_sha256':sha(dumps(parsed)),
            'fixup':fixup,'added_model_calls':0,'semantic_or_source_changes':False}))
    return result


def main():
    request=json.load(sys.stdin)
    run=sys.argv[1]
    if request['run_id']!=run:
        raise ValueError('Run identity mismatch')
    question=QUESTIONS[request['question_id']]
    allowed=request['allowed_records']
    # A caller may supply only the question text, never expected answers or reference passages.
    task=request.get('task_en',question['task'])
    if not isinstance(task,str) or not 1<=len(task)<=2000:raise ValueError('Invalid task')
    structural_output=structural.enabled(allowed)
    rules=SYSTEM_RULES.split('Answer ONLY')[0] if structural_output else SYSTEM_RULES
    prompt=rules+'\nTask: '+task+'\nAllowed snapshot keys: '+dumps(allowed)
    schema=structural.TypedModelResultOperands if structural_output else ReviewResult
    if structural_output:prompt+='\n'+structural.CURRENT_TYPED_INSTRUCTION
    prompt+='\nFinal response must validate against this JSON schema: '+dumps(schema.model_json_schema())
    if request.get('comparison'):
        prompt+='\nCompare both allowed annual snapshots and retain their reporting years.'
    home=DATA/'dsh-home'
    workspace=DATA/'agent-workspace'
    workspace.mkdir(exist_ok=True)
    started=time.monotonic()
    with DeepSeekHarness(profile='pm-review',patches=(str(CODE_DIR/'dsh/pm-review.patch.yml'),),
        dsh_home=str(home),cwd=str(workspace),model='deepseek-flash',reasoning_effort='low',max_tokens=8192,
        api_key=(DATA/'proxy-token').read_text()+'.'+run,base_url=PROXY_URL+'/v1',
        env={'PM_RUN_ID':run,'PM_TOOL_TOKEN':request['tool_token'],'PM_APP_URL':APP_URL},request_timeout_seconds=structural.RUN_TIMEOUT_SECONDS-5) as harness:
        diagnostics=harness.client._runtime_diagnostics()
        if diagnostics:
            raise RuntimeError('DSH plugin startup failed')
        review_instruction=(structural.SOURCE_REVIEW_INSTRUCTION
                            if structural_output else REVIEW_INSTRUCTION)
        feedback=(lambda text: draft_review_feedback(text,run,allowed,task)) if structural_output else None
        response=reviewed_response(harness,prompt,run,started,review_instruction,feedback)
        result=validate_result(response.final_response,run,allowed,structural_output,task)
    with connect() as db:
        tools=[dict(row) for row in db.execute('SELECT tool_name,error FROM tool_events WHERE run_id=?',(run,))]
    if not any(row['tool_name']=='get_project_facts' and not row['error'] for row in tools):
        raise ValueError('No verified facts tool call')
    if not any(row['tool_name']=='search_project_evidence' and not row['error'] for row in tools):
        raise ValueError('No verified evidence tool call')
    fatal=next((row['error'] for row in tools if row['error'] in ('TOOL_DENIED','TOOL_BUDGET_EXCEEDED')),None)
    if fatal:raise RuntimeError(fatal)
    covered={item['record_key'] for item in result['evidence']}
    incomplete=any(row['error'] for row in tools) or not covered or result.get('relation_evidence_incomplete',False)
    substantive=any(not is_exemption_notice(item['quote_en']) for item in result['evidence'])
    if covered and not substantive:
        incomplete=True
        # Preserve the original model response in its trace; expose only the
        # verified availability boundary when no substantive source was retrieved.
        result=withheld_evidence_result(result['evidence'])
    partial_year=(question.get('compare') or request.get('comparison')) and not set(allowed).issubset(covered)
    if partial_year:
        incomplete=True
        result['unknowns'].append('两年度原文覆盖不完整，不能声称完成跨年复核。')
        if result.get('judgment_encoding') in ('model_selected_relations_basic','model_selected_relations_operands','model_selected_relations_dates','model_selected_relations_coverage'):
            result['availability_notes']=['两年度原文覆盖不完整，不能声称完成跨年复核。']
    diagnostic=('PARTIAL_YEAR_COVERAGE' if partial_year else next((row['error'] for row in tools if row['error']),None)
        or ('RELATION_UNCONFIRMED' if result.get('relation_evidence_incomplete') else 'NO_EVIDENCE')) if incomplete else None
    print(dumps({'state':'insufficient_evidence' if incomplete else 'completed','result':result,'error_code':diagnostic,
        'session_id':response.session_id,'duration_ms':round((time.monotonic()-started)*1000)}),flush=True)


if __name__=='__main__':
    try:
        main()
    except Exception as exc:
        code=failure_code(exc,sys.argv[1])
        print(dumps({'state':'failed','error_code':code}),flush=True)
        raise SystemExit(1)
