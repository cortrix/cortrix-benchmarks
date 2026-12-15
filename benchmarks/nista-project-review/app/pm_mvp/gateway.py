"""Read-only business gateway; every tool is scoped to a persisted run."""
import json
import re
import secrets
import sqlite3
import time
import uuid
import httpx
from fastapi import FastAPI, APIRouter, Request
from fastapi.responses import JSONResponse
from .data import connect, snapshot, sha, dumps, migrate
from .money import literal_money_annotations
from .errors import error_payload
from . import core,trace

app=FastAPI(docs_url=None,redoc_url=None)
router=APIRouter()
TOOLS={'get_project_facts','list_project_snapshots','search_project_evidence','get_source_excerpt'}


class ToolBudgetExceeded(PermissionError):
    pass


def classify_error(exc):
    if isinstance(exc,ToolBudgetExceeded):return 'TOOL_BUDGET_EXCEEDED',429,'TOOL_SCOPE_REJECTED'
    if isinstance(exc,PermissionError):return 'TOOL_DENIED',403,'TOOL_SCOPE_REJECTED'
    if isinstance(exc,(ValueError,KeyError)):return 'INVALID_TOOL_INPUT',400,'INVALID_TOOL_INPUT'
    if isinstance(exc,core.CoverageError):return exc.code,503,'EVIDENCE_COVERAGE_INCOMPLETE'
    if isinstance(exc,httpx.HTTPError):return 'CORE_UNAVAILABLE',503,'EVIDENCE_SERVICE_UNAVAILABLE'
    if isinstance(exc,sqlite3.Error):return 'STORAGE_UNAVAILABLE',503,'EVIDENCE_SERVICE_UNAVAILABLE'
    return 'HTTP_ERROR',503,'EVIDENCE_SERVICE_UNAVAILABLE'


def setup():
    migrate()
    with connect() as db:
        db.executescript('''
        CREATE TABLE IF NOT EXISTS tool_context (
          run_id TEXT PRIMARY KEY, token_sha TEXT NOT NULL, allowed_records TEXT NOT NULL,
          call_count INTEGER NOT NULL DEFAULT 0, created_at REAL NOT NULL);
        CREATE TABLE IF NOT EXISTS tool_events (
          event_id TEXT PRIMARY KEY, run_id TEXT NOT NULL, tool_name TEXT NOT NULL,
          args_sha TEXT NOT NULL, evidence_ids TEXT NOT NULL, duration_ms INTEGER,
          error TEXT, created_at REAL NOT NULL);
        CREATE TABLE IF NOT EXISTS run_evidence (
          run_id TEXT NOT NULL, evidence_id TEXT NOT NULL, payload TEXT NOT NULL,
          PRIMARY KEY(run_id,evidence_id));
        CREATE TABLE IF NOT EXISTS run_facts (
          run_id TEXT NOT NULL, record_key TEXT NOT NULL, PRIMARY KEY(run_id,record_key));
        ''')
        if 'search_count' not in {row[1] for row in db.execute('PRAGMA table_info(tool_context)')}:
            db.execute('ALTER TABLE tool_context ADD COLUMN search_count INTEGER NOT NULL DEFAULT 0')
            db.execute("UPDATE tool_context SET search_count=(SELECT COUNT(*) FROM tool_events WHERE tool_events.run_id=tool_context.run_id AND tool_name='search_project_evidence')")
        if 'retrieval_mode' not in {row[1] for row in db.execute('PRAGMA table_info(tool_context)')}:
            db.execute("ALTER TABLE tool_context ADD COLUMN retrieval_mode TEXT NOT NULL DEFAULT 'core'")
        if 'tool_call_id' not in {row[1] for row in db.execute('PRAGMA table_info(tool_events)')}:
            # Historical calls without a captured DSH identity must remain unknown.
            db.execute('ALTER TABLE tool_events ADD COLUMN tool_call_id TEXT')


def create_context(records,run=None,retrieval_mode='core'):
    from .baselines import MODES
    if retrieval_mode not in MODES:raise ValueError('Unknown retrieval mode')
    setup()
    run=run or uuid.uuid4().hex
    token=secrets.token_urlsafe(32)
    with connect() as db:
        for record in records:
            if not db.execute('SELECT 1 FROM project_snapshot WHERE record_key=?',(record,)).fetchone():
                raise ValueError('Unknown allowed record')
        db.execute('INSERT INTO tool_context (run_id,token_sha,allowed_records,call_count,created_at) VALUES (?,?,?,0,?)',(run,sha(token),dumps(records),time.time()))
        db.execute('UPDATE tool_context SET retrieval_mode=? WHERE run_id=?',(retrieval_mode,run))
    return run,token


def invoke(run,name,args,authorization,*,tool_call_id=None,request_id=None):
    started=time.monotonic()
    event=request_id or uuid.uuid4().hex
    authenticated=False
    call_id=None
    evidence=[]
    error=None
    try:
        with connect() as db:
            db.execute('BEGIN IMMEDIATE')
            context=db.execute('SELECT * FROM tool_context WHERE run_id=?',(run,)).fetchone()
            if not context or not secrets.compare_digest(sha(authorization.removeprefix('Bearer ')),context['token_sha']):
                raise PermissionError('Invalid tool credential')
            authenticated=True
            if tool_call_id is not None:
                if not isinstance(tool_call_id,str) or not re.fullmatch(r'[A-Za-z0-9_.:-]{1,200}',tool_call_id):
                    raise ValueError('Invalid tool call identity')
                call_id=tool_call_id
            if name not in TOOLS:
                raise PermissionError('Tool capability denied')
            if context['call_count']>=8:
                raise ToolBudgetExceeded('Tool call limit exceeded')
            if name=='search_project_evidence':
                if context['search_count']>=3:
                    raise ToolBudgetExceeded('Evidence search limit exceeded')
                if not db.execute('SELECT 1 FROM run_facts WHERE run_id=? AND record_key=?',(run,args.get('record_key'))).fetchone():
                    raise PermissionError('Read snapshot facts before evidence retrieval')
                db.execute('UPDATE tool_context SET search_count=search_count+1 WHERE run_id=?',(run,))
            allowed=json.loads(context['allowed_records'])
            db.execute('UPDATE tool_context SET call_count=call_count+1 WHERE run_id=?',(run,))
        if name in ('get_project_facts','search_project_evidence') and args.get('record_key') not in allowed:
            raise PermissionError('Snapshot is outside this run')
        if name=='get_project_facts':
            fact=snapshot(args['record_key'])
            # Narratives are retrieved through the evidence tool, never inserted as gold answers.
            from .data import NARRATIVES
            facts={k:v for k,v in fact['raw_fields'].items() if k not in NARRATIVES}
            data={'record_key':fact['record_key'],'project_key':fact['project_key'],
                'report_year':fact['report_year'],'snapshot_date':fact['snapshot_date'],
                'raw_fields':facts,'financial_values':fact['financial_values'],
                'fact_refs':{key:fact['record_key']+'::'+key for key in facts},
                'linked_record_keys':[key for key in fact['linked_record_keys'] if key in allowed]}
            warnings=['Unknown or different price bases cannot establish comparable cost changes.']
            with connect() as db:
                db.execute('INSERT OR IGNORE INTO run_facts VALUES (?,?)',(run,args['record_key']))
        elif name=='list_project_snapshots':
            data=[]
            for record in allowed:
                fact=snapshot(record)
                if fact['project_key']==args.get('project_key'):
                    data.append({'record_key':record,'report_year':fact['report_year'],'project_name':fact['project_name']})
            if not data:
                raise PermissionError('Project is outside this run')
            warnings=['Only exact nonempty IDs link annual snapshots; missing records do not prove closure.']
        elif name=='search_project_evidence':
            year=snapshot(args['record_key'])['report_year']
            per_year_count=sum(snapshot(key)['report_year']==year for key in allowed)
            requested=args.get('top_k',5)
            if not isinstance(requested,int) or not 1<=requested<=5:raise ValueError('Invalid top_k')
            top_k=min(requested,max(1,5//per_year_count))
            with trace.bind(run,event):
                result=core.search(args['record_key'],args.get('query_en'),top_k,context['retrieval_mode'])
            evidence=result['evidence'];warnings=result['warnings']
            data={'retrieved_chunk_count':result['retrieved_chunk_count'],'coverage_ratio':result['meta']['coverage_ratio'],'top_k_limit':top_k}
            if result['meta'].get('retrieval_context_policy'):
                data['retrieval_context_policy']=result['meta']['retrieval_context_policy']
                data['list_groups']=result['meta']['list_groups']
            with connect() as db:
                for item in evidence:
                    db.execute('INSERT OR IGNORE INTO run_evidence VALUES (?,?,?)',(run,item['evidence_id'],dumps(item)))
        else:
            with connect() as db:
                row=db.execute('SELECT payload FROM run_evidence WHERE run_id=? AND evidence_id=?',(run,args.get('evidence_id'))).fetchone()
            if not row:
                raise PermissionError('Unknown evidence reference')
            evidence=[json.loads(row['payload'])];data={};warnings=[]
        # Internal provenance remains in run_evidence. The model needs only the
        # canonical citation ID; exposing competing digests invites ID confusion.
        visible_evidence=[{key:item[key] for key in
            ('evidence_id','record_key','report_year','source_column','quote_en','authority_names_in_source_column')
            if key in item} for item in evidence]
        for item in visible_evidence:
            annotations=literal_money_annotations(item['quote_en'])
            if annotations:item['literal_money']=annotations
        if evidence:
            from .relation_policy import coverage_groups
            facts = {item['record_key']: snapshot(item['record_key']) for item in evidence}
            groups = coverage_groups(facts, evidence)
            if groups:
                data = {**data, 'coverage_groups': [
                    {'group_id': group['group_id'], 'items': [
                        {'evidence_ids': item['evidence_ids']} for item in group['items']]}
                    for group in groups]}
        return {'schema_version':'1','data':data,'evidence':visible_evidence,'warnings':warnings,'request_id':event}
    except Exception as exc:
        error=classify_error(exc)[0]
        raise
    finally:
        # Invalid credentials cannot append arbitrary records to another run.
        if authenticated:
            with connect() as db:
                db.execute('INSERT INTO tool_events (event_id,run_id,tool_name,args_sha,evidence_ids,duration_ms,error,created_at,tool_call_id) VALUES (?,?,?,?,?,?,?,?,?)',
                    (event,run,name,sha(dumps(args)),dumps([e['evidence_id'] for e in evidence]),
                     round((time.monotonic()-started)*1000),error,time.time(),call_id))
                metadata={'operation':name if name in TOOLS else 'unregistered_tool','tool_call_id':call_id,'evidence_count':len(evidence)}
                trace.record(run,'tool',event,'finished',duration_ms=round((time.monotonic()-started)*1000),
                    error_code=error,metadata=metadata,db=db)
                if name in ('get_project_facts','list_project_snapshots','get_source_excerpt') and error is None:
                    trace.record(run,'sql',event,'finished',duration_ms=round((time.monotonic()-started)*1000),metadata=metadata,db=db)


@router.post('/internal/runs/{run}/tools/{name}')
def tool_endpoint(run:str,name:str,request:Request,body:dict):
    request_id=uuid.uuid4().hex
    try:
        return invoke(run,name,body,request.headers.get('authorization',''),
            tool_call_id=request.headers.get('x-pm-tool-call-id'),request_id=request_id)
    except Exception as exc:
        code,status,compat=classify_error(exc)
        return JSONResponse({'schema_version':'1','data':None,'evidence':[],'warnings':[],
            'request_id':request_id,'error':error_payload(code,run),'compat_error':compat},status_code=status)


@app.get('/api/health')
def health():
    return {'stage':'tool_gateway','ready':True}


setup()
app.include_router(router)
