"""Chinese review application with persistent runs, evidence and human-saved drafts."""
import asyncio
import hashlib
import json
import os
import secrets
import signal
import sqlite3
import time
import uuid
from contextlib import asynccontextmanager
from datetime import date
from pathlib import Path
import httpx
from fastapi import FastAPI,Request,HTTPException,Header
from fastapi.responses import FileResponse,JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException
from .data import DATA,connect,snapshot,sha,dumps,SOURCES
from .gateway import router,create_context,setup as setup_tools
from .contracts import QUESTIONS,CASE_NAMES,ReviewRequest,DraftRequest
from .adapters import ADAPTERS
from .errors import error_payload
from . import trace,draft_evidence
from .translations import catalog as translation_catalog
from .structural import RUN_TIMEOUT_SECONDS
from .settings import CORE_URL,PROXY_URL

ROOT=Path(__file__).resolve().parents[1]
BUILD_SHA=sha(''.join(str(p.relative_to(ROOT))+':'+sha(p.read_bytes())+'\n' for p in sorted(ROOT.rglob('*'))
    if p.is_file() and '__pycache__' not in p.parts and 'tests' not in p.parts and p.suffix in ('.py','.js','.css','.html','.yml','.json','.ts','.mjs')))
JOBS={}
PROCESSES={}
SEMAPHORE=asyncio.Semaphore(2)
ACTIVE_STATES=('queued','agent_running','validating')


def event(db,run,record,kind,payload=None):
    identifier=uuid.uuid4().hex
    context=db.execute('SELECT dataset_set_id FROM agent_runs WHERE run_id=?',(run,)).fetchone()
    db.execute('INSERT INTO review_events (event_id,run_id,record_key,event_type,occurred_at,payload,dataset_set_id) VALUES (?,?,?,?,?,?,?)',
        (identifier,run,record,kind,time.time(),dumps(payload or {}),context[0] if context else None))
    db.execute('UPDATE agent_runs SET last_event_id=? WHERE run_id=?',(identifier,run))
    trace.record(run,'draft' if kind.startswith('draft_') else 'application',identifier,'finished',
        metadata={'operation':kind},db=db)
    return identifier


def setup():
    setup_tools()
    with connect() as db:
        db.executescript('''
        CREATE TABLE IF NOT EXISTS agent_runs (
          run_id TEXT PRIMARY KEY, record_key TEXT NOT NULL, question_id TEXT NOT NULL,
          backend TEXT NOT NULL, session_id TEXT, request_hash TEXT NOT NULL, idempotency_key TEXT NOT NULL UNIQUE,
          dataset_set_id TEXT NOT NULL, allowed_records TEXT NOT NULL, state TEXT NOT NULL,
          result_json TEXT, error_code TEXT, created_at REAL NOT NULL, updated_at REAL NOT NULL,
          duration_ms INTEGER, build_sha TEXT NOT NULL, worker_pid INTEGER);
        CREATE TABLE IF NOT EXISTS review_events (
          event_id TEXT PRIMARY KEY, run_id TEXT, record_key TEXT NOT NULL, event_type TEXT NOT NULL,
          occurred_at REAL NOT NULL, payload TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS drafts (
          draft_id TEXT PRIMARY KEY, run_id TEXT NOT NULL REFERENCES agent_runs, record_key TEXT NOT NULL,
          dataset_set_id TEXT NOT NULL, linked_record_keys TEXT NOT NULL, source_revisions TEXT NOT NULL,
          backend TEXT NOT NULL, session_id TEXT, content_json TEXT NOT NULL, evidence_json TEXT NOT NULL,
          version INTEGER NOT NULL, created_at REAL NOT NULL, updated_at REAL NOT NULL,
          idempotency_key TEXT NOT NULL UNIQUE, request_hash TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS web_sessions (token_sha TEXT PRIMARY KEY, expires_at REAL NOT NULL);
        ''')
        if 'last_event_id' not in {row[1] for row in db.execute('PRAGMA table_info(agent_runs)')}:
            db.execute('ALTER TABLE agent_runs ADD COLUMN last_event_id TEXT')
        if 'dataset_set_id' not in {row[1] for row in db.execute('PRAGMA table_info(review_events)')}:
            db.execute('ALTER TABLE review_events ADD COLUMN dataset_set_id TEXT')
        trace.setup(db)
        draft_evidence.setup(db)
    token_file=DATA/'access-token'
    if not token_file.exists():
        fd=os.open(token_file,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
        with os.fdopen(fd,'w') as f:f.write(secrets.token_urlsafe(32))


def update_run(run,state,**fields):
    with connect() as db:
        current=db.execute('SELECT * FROM agent_runs WHERE run_id=?',(run,)).fetchone()
        if not current:return
        if current['state'] not in ACTIVE_STATES:return
        values={'state':state,'updated_at':time.time(),**fields}
        db.execute('UPDATE agent_runs SET '+','.join(k+'=?' for k in values)+' WHERE run_id=?',(*values.values(),run))
        if state in ('completed','insufficient_evidence','failed'):
            event(db,run,current['record_key'],state,{'error_code':fields.get('error_code')})


async def execute_run(run,request,tool_token,allowed):
    adapter=ADAPTERS[request.agent_backend]
    process=None
    acquired=False
    started=time.monotonic()
    try:
        # The deadline includes queue time and startup, not only model communication.
        async with asyncio.timeout(RUN_TIMEOUT_SECONDS):
            await SEMAPHORE.acquire()
            acquired=True
            process,payload=await adapter.start_run(run,{'run_id':run,'tool_token':tool_token,
                'question_id':request.question_id,'allowed_records':allowed,
                'comparison':bool(QUESTIONS[request.question_id].get('compare') or request.comparison_year)})
            PROCESSES[run]=(adapter,process)
            update_run(run,'agent_running',worker_pid=process.pid,session_id=run)
            stdout,stderr=await process.communicate(payload)
            update_run(run,'validating')
            response=json.loads(stdout.decode().strip().splitlines()[-1])
            if process.returncode!=0 or response.get('state')=='failed':
                update_run(run,'failed',error_code=response.get('error_code','AGENT_FAILED'),
                    duration_ms=round((time.monotonic()-started)*1000))
            else:
                update_run(run,response['state'],result_json=dumps(response['result']),
                    duration_ms=round((time.monotonic()-started)*1000),session_id=response['session_id'],error_code=response.get('error_code'))
    except asyncio.TimeoutError:
        update_run(run,'failed',error_code='RUN_TIMEOUT',duration_ms=round((time.monotonic()-started)*1000))
    except asyncio.CancelledError:
        update_run(run,'failed',error_code='INTERRUPTED',duration_ms=round((time.monotonic()-started)*1000))
        raise
    except Exception:
        update_run(run,'failed',error_code='AGENT_UNAVAILABLE',duration_ms=round((time.monotonic()-started)*1000))
    finally:
        if process:await adapter.cancel(process)
        if acquired:SEMAPHORE.release()
        PROCESSES.pop(run,None)
        JOBS.pop(run,None)


@asynccontextmanager
async def lifespan(app):
    setup()
    with connect() as db:
        interrupted=list(db.execute("SELECT * FROM agent_runs WHERE state IN ('queued','agent_running','validating')"))
        for row in interrupted:
            pid=row['worker_pid']
            if pid:
                path=Path(f'/proc/{pid}/cmdline')
                if path.exists() and b'pm_mvp.worker' in path.read_bytes() and row['run_id'].encode() in path.read_bytes():
                    try:os.killpg(pid,signal.SIGTERM)
                    except ProcessLookupError:pass
            db.execute("UPDATE agent_runs SET state='failed',error_code='INTERRUPTED',updated_at=? WHERE run_id=?",(time.time(),row['run_id']))
            event(db,row['run_id'],row['record_key'],'failed',{'error_code':'INTERRUPTED'})
    yield
    pending=list(JOBS.values())
    for task in pending:task.cancel()
    if pending:await asyncio.gather(*pending,return_exceptions=True)


app=FastAPI(title='基于 AI Agent 的工程管理全链路智能复检',version='1',lifespan=lifespan)
app.include_router(router)


@app.exception_handler(StarletteHTTPException)
async def http_error(request:Request,exc:StarletteHTTPException):
    code=exc.detail if isinstance(exc.detail,str) else 'HTTP_ERROR'
    return JSONResponse(error_payload(code),status_code=exc.status_code)


@app.exception_handler(RequestValidationError)
async def validation_error(request:Request,exc:RequestValidationError):
    return JSONResponse(error_payload('REQUEST_VALIDATION_ERROR'),status_code=422)


@app.exception_handler(sqlite3.Error)
async def storage_error(request:Request,exc:sqlite3.Error):
    # Keep driver diagnostics internal and preserve a usable HTTP connection for retry.
    draft_write=request.method in ('POST','PATCH') and (
        request.url.path=='/api/drafts' or request.url.path.startswith('/api/drafts/'))
    return JSONResponse(error_payload('DRAFT_WRITE_FAILED' if draft_write else 'STORAGE_UNAVAILABLE'),status_code=503)


@app.exception_handler(draft_evidence.EvidenceMismatch)
async def evidence_error(request:Request,exc:draft_evidence.EvidenceMismatch):
    payload=error_payload('SOURCE_MISMATCH')
    payload['message_zh']='草稿的原文依据未通过保存版本核验，本次操作未完成。'
    return JSONResponse(payload,status_code=409)


@app.middleware('http')
async def access(request:Request,call_next):
    path=request.url.path
    if path.startswith('/internal/') and request.client.host not in ('127.0.0.1','::1'):
        return JSONResponse(error_payload('LOCAL_TOOL_ONLY'),status_code=403)
    if path.startswith('/api/') and path not in ('/api/health','/api/session'):
        token=request.cookies.get('pm_session','')
        with connect() as db:
            authorized=db.execute('SELECT 1 FROM web_sessions WHERE token_sha=? AND expires_at>?',(sha(token),time.time())).fetchone()
        if not authorized:return JSONResponse(error_payload('LOGIN_REQUIRED'),status_code=401)
    if path.startswith('/api/') and request.method in ('POST','PATCH','DELETE'):
        if request.headers.get('x-pm-request')!='1':
            return JSONResponse(error_payload('REQUEST_HEADER_REQUIRED'),status_code=403)
        origin=request.headers.get('origin')
        if origin and origin.rstrip('/')!=str(request.base_url).rstrip('/'):
            return JSONResponse(error_payload('ORIGIN_REJECTED'),status_code=403)
    response=await call_next(request)
    response.headers['X-Content-Type-Options']='nosniff'
    response.headers['Referrer-Policy']='no-referrer'
    response.headers['Cache-Control']='no-store'
    response.headers['Content-Security-Policy']="default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
    return response


@app.post('/api/session')
def login(body:dict):
    token=body.get('token','')
    if not isinstance(token,str) or not secrets.compare_digest(token,(DATA/'access-token').read_text()):
        raise HTTPException(401,detail='ACCESS_TOKEN_INVALID')
    session=secrets.token_urlsafe(32)
    with connect() as db:
        db.execute('DELETE FROM web_sessions WHERE expires_at<?',(time.time(),))
        db.execute('INSERT INTO web_sessions VALUES (?,?)',(sha(session),time.time()+8*3600))
    response=JSONResponse({'authenticated':True})
    response.set_cookie('pm_session',session,httponly=True,samesite='strict',max_age=8*3600)
    return response


@app.get('/api/health')
async def health():
    with connect() as db:
        counts={r[0]:r[1] for r in db.execute("SELECT p.report_year,COUNT(*) FROM ingest i JOIN project_snapshot p USING(record_key) WHERE i.state='completed' GROUP BY p.report_year")}
        dataset=db.execute('SELECT dataset_set_id FROM dataset_sets WHERE published=1').fetchone()
    core_ready=False;model_ready=False
    budget=None
    async with httpx.AsyncClient(timeout=3,trust_env=False) as client:
        try:
            result=await client.get(CORE_URL+'/api/v1/system/health/ready')
            core_ready=result.status_code==200 and result.json().get('status')=='ready'
        except Exception:pass
        try:
            result=await client.get(PROXY_URL+'/health')
            proxy=result.json();budget=proxy['budget'];model_ready=proxy['ready'] and float(budget['remaining_upper_bound'])>=10
        except Exception:pass
    return {'ready':bool(dataset) and core_ready and model_ready,'storage_ready':core_ready,
        'model_ready':model_ready,'agent':'DeepSeek Harness','model':'DeepSeek Flash',
        'ingested':counts,'targets':{'2024-25':213,'2025-26':189},'budget':budget,'build_sha':BUILD_SHA}


@app.get('/api/agents')
async def agents():
    status=await health()
    return {'adapters':[{'id':key,'name':'DeepSeek Harness','version':adapter.version,
        'ready':status['ready']} for key,adapter in ADAPTERS.items()]}


@app.get('/api/translations')
def translations():
    return translation_catalog()


def public_snapshot(row):
    value=dict(row)
    value['name_zh']=CASE_NAMES.get(value.get('external_id'),'')
    for key in ('namespace','document_path','document_sha256','date_status_json','raw_row_json'):
        value.pop(key,None)
    return value


@app.get('/api/projects')
def projects(report_year:str='2025-26',department:str='',rating:str='',q:str='',limit:int=25,offset:int=0):
    if report_year not in ('2024-25','2025-26','all') or not 1<=limit<=100 or offset<0:
        raise HTTPException(400,detail='INVALID_FILTER')
    where=[];params=[]
    if report_year!='all':where.append('p.report_year=?');params.append(report_year)
    if department:where.append('upper(p.department)=upper(?)');params.append(department)
    if rating:
        if rating=='OTHER':
            where.append("upper(trim(p.ipa_rating)) NOT IN ('GREEN','AMBER','RED') AND upper(trim(p.sro_rating)) NOT IN ('GREEN','AMBER','RED')")
        else:
            where.append('(upper(trim(p.ipa_rating))=? OR upper(trim(p.sro_rating))=?)');params.extend([rating.upper()]*2)
    if q:where.append('(p.project_name LIKE ? OR p.external_id LIKE ?)');params.extend(['%'+q+'%']*2)
    clause=' WHERE '+' AND '.join(where) if where else ''
    with connect() as db:
        total=db.execute('SELECT COUNT(*) FROM project_snapshot p'+clause,params).fetchone()[0]
        rows=db.execute('SELECT p.* FROM project_snapshot p'+clause+' ORDER BY p.report_year DESC,p.record_ordinal LIMIT ? OFFSET ?',(*params,limit,offset)).fetchall()
        items=[]
        for row in rows:
            item=public_snapshot(row)
            run=db.execute('SELECT * FROM agent_runs WHERE record_key=? ORDER BY created_at DESC LIMIT 1',(row['record_key'],)).fetchone()
            item.update(latest_run_id=run['run_id'] if run else None,review_status=run['state'] if run else 'not_reviewed',
                last_reviewed_at=run['updated_at'] if run else None,
                finding_count=sum(c['kind']=='needs_confirmation' for c in json.loads(run['result_json'])['claims']) if run and run['result_json'] else None)
            items.append(item)
        dataset=db.execute('SELECT dataset_set_id,published FROM dataset_sets ORDER BY published DESC LIMIT 1').fetchone()
        departments=[r[0] for r in db.execute('SELECT DISTINCT upper(department) FROM project_snapshot ORDER BY upper(department)')]
    return {'total':total,'items':items,'offset':offset,'limit':limit,'dataset_set_id':dataset[0],
        'dataset_ready':bool(dataset[1]),'departments':departments}


@app.get('/api/projects/{record}')
def project_detail(record:str):
    try:fact=snapshot(record)
    except KeyError:raise HTTPException(404,detail='PROJECT_NOT_FOUND')
    options=[{'id':key,'label':value['label']} for key,value in QUESTIONS.items() if value.get('project') in (None,fact['external_id'])]
    public=public_snapshot(fact)
    public['raw_fields']=fact['raw_fields']
    public['questions']=options
    public['linked_snapshots']=[public_snapshot(snapshot(key)) for key in fact['linked_record_keys']]
    return public


@app.get('/api/projects/{record}/history')
def history(record:str,limit:int=20,offset:int=0):
    if not 1<=limit<=100 or offset<0:raise HTTPException(400,detail='INVALID_PAGINATION')
    detail=project_detail(record)
    with connect() as db:
        items=[dict(r) for r in db.execute('SELECT * FROM review_events WHERE record_key=? ORDER BY occurred_at DESC LIMIT ? OFFSET ?',(record,limit,offset))]
        total=db.execute('SELECT COUNT(*) FROM review_events WHERE record_key=?',(record,)).fetchone()[0]
    for item in items:item.update(source_kind='application_event',payload=json.loads(item['payload']))
    return {'total':total,'events':items,'official_snapshots':[
        {'source_kind':'official_snapshot','record_key':s['record_key'],'report_year':s['report_year'],
            'snapshot_date':s['snapshot_date'],'ipa_rating':s['ipa_rating'],'sro_rating':s['sro_rating'],
            'end_raw':s['end_raw']} for s in [detail]+detail['linked_snapshots']]}


def validate_request(body):
    if body.agent_backend not in ADAPTERS:raise HTTPException(400,detail='AGENT_NOT_ENABLED')
    if body.question_id not in QUESTIONS:raise HTTPException(400,detail='QUESTION_NOT_ENABLED')
    fact=project_detail(body.record_key)
    question=QUESTIONS[body.question_id]
    if question.get('project') not in (None,fact['external_id']):raise HTTPException(400,detail='CASE_QUESTION_MISMATCH')
    return fact,question


@app.post('/api/reviews/validate')
def preflight_review(body:ReviewRequest):
    fact,question=validate_request(body)
    return {'allowed':True,'record_key':fact['record_key'],'question_id':body.question_id,
        'execution_performed':False,'comparison_available':bool(fact['linked_snapshots'])}


@app.post('/api/reviews',status_code=202)
async def create_review(body:ReviewRequest):
    fact,question=validate_request(body)
    request_hash=sha(dumps(body.model_dump(exclude={'idempotency_key'})))
    with connect() as db:
        existing=db.execute('SELECT run_id,request_hash FROM agent_runs WHERE idempotency_key=?',(body.idempotency_key,)).fetchone()
        if existing:
            if existing['request_hash']!=request_hash:raise HTTPException(409,detail='IDEMPOTENCY_CONFLICT')
            return {'run_id':existing['run_id'],'reused':True}
        dataset=db.execute('SELECT dataset_set_id FROM dataset_sets WHERE published=1').fetchone()
    if not dataset:raise HTTPException(503,detail='DATASET_NOT_READY')
    allowed=[body.record_key]
    comparison=question.get('compare') or body.comparison_year is not None
    if comparison:
        allowed += [s['record_key'] for s in fact['linked_snapshots'] if body.comparison_year in (None,s['report_year'])]
    run,token=create_context(allowed)
    now=time.time()
    with connect() as db:
        db.execute('BEGIN IMMEDIATE')
        existing=db.execute('SELECT run_id,request_hash FROM agent_runs WHERE idempotency_key=?',(body.idempotency_key,)).fetchone()
        if existing:
            db.execute('DELETE FROM tool_context WHERE run_id=?',(run,))
            if existing['request_hash']!=request_hash:raise HTTPException(409,detail='IDEMPOTENCY_CONFLICT')
            return {'run_id':existing['run_id'],'reused':True}
        db.execute('INSERT INTO agent_runs (run_id,record_key,question_id,backend,session_id,request_hash,idempotency_key,dataset_set_id,allowed_records,state,result_json,error_code,created_at,updated_at,duration_ms,build_sha,worker_pid) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
            (run,body.record_key,body.question_id,body.agent_backend,None,request_hash,body.idempotency_key,
             dataset[0],dumps(allowed),'queued',None,None,now,now,None,BUILD_SHA,None))
        event(db,run,body.record_key,'started',{'question_id':body.question_id,'dataset_set_id':dataset[0]})
    if comparison and len(allowed)<2:
        result={'claims':[],'unknowns':['未找到可确认的对应快照，不能完成跨年对照。'],
            'suggested_actions':['补充带有可核验项目标识的上一年度原始材料。'],'evidence':[],'origin':'application_precheck'}
        update_run(run,'insufficient_evidence',result_json=dumps(result),duration_ms=0,error_code='PARTIAL_YEAR_COVERAGE')
    else:
        JOBS[run]=asyncio.create_task(execute_run(run,body,token,allowed))
    return {'run_id':run,'reused':False}


@app.get('/api/runs/{run}')
def get_run(run:str):
    with connect() as db:
        row=db.execute('SELECT * FROM agent_runs WHERE run_id=?',(run,)).fetchone()
        if not row:raise HTTPException(404,detail='RUN_NOT_FOUND')
        events=[dict(e) for e in db.execute('SELECT event_id,event_id AS request_id,tool_call_id,tool_name,duration_ms,error,created_at FROM tool_events WHERE run_id=? ORDER BY created_at',(run,))]
        spans=[dict(e) for e in db.execute('SELECT event_id,request_id,operation_id,layer,phase,occurred_at,duration_ms,error_code FROM request_events WHERE request_id=? ORDER BY occurred_at,rowid',(run,))]
    result=dict(row)
    result['result']=json.loads(result.pop('result_json')) if row['result_json'] else None
    result['allowed_records']=json.loads(result['allowed_records'])
    result['tool_events']=events
    result['request_id']=run
    result['trace_events']=spans
    result['error']=error_payload(row['error_code'],run) if row['error_code'] else None
    for key in ('worker_pid','request_hash','idempotency_key'):result.pop(key,None)
    return result


@app.post('/api/runs/{run}/cancel')
async def cancel_run(run:str):
    get_run(run)
    task=JOBS.get(run)
    if task:
        task.cancel()
        await asyncio.gather(task,return_exceptions=True)
        update_run(run,'failed',error_code='INTERRUPTED')
        JOBS.pop(run,None)
    return get_run(run)


def draft_content(body):
    values=body.model_dump(exclude={'idempotency_key'})
    if values['due_date']:
        try:date.fromisoformat(values['due_date'])
        except ValueError:raise HTTPException(400,detail='INVALID_DUE_DATE')
    if any(not q.strip() or len(q)>500 for q in values['questions']):
        raise HTTPException(400,detail='INVALID_DRAFT_QUESTION')
    return values


@app.post('/api/drafts',status_code=201)
def save_draft(body:DraftRequest):
    content=draft_content(body)
    request_hash=sha(dumps(content))
    with connect() as db:
        db.execute('BEGIN IMMEDIATE')
        existing=db.execute('SELECT draft_id,request_hash FROM drafts WHERE idempotency_key=?',(body.idempotency_key,)).fetchone()
        if existing:
            if existing['request_hash']!=request_hash:raise HTTPException(409,detail='IDEMPOTENCY_CONFLICT')
            return {'draft_id':existing['draft_id'],'reused':True}
        run=db.execute('SELECT * FROM agent_runs WHERE run_id=?',(body.run_id,)).fetchone()
        if not run or run['state'] not in ('completed','insufficient_evidence') or not run['result_json']:
            raise HTTPException(409,detail='RUN_NOT_SAVEABLE')
        records=json.loads(run['allowed_records'])
        revisions={r:db.execute('SELECT source_revision FROM project_snapshot WHERE record_key=?',(r,)).fetchone()[0] for r in records}
        content['review_result']=json.loads(run['result_json'])
        content['fact_snapshots']={}
        for record in records:
            source=db.execute('SELECT raw_row_json,report_year,source_url,source_revision,record_ordinal FROM project_snapshot WHERE record_key=?',(record,)).fetchone()
            content['fact_snapshots'][record]={'raw_fields':json.loads(source['raw_row_json']),
                'report_year':source['report_year'],'source_url':source['source_url'],
                'source_revision':source['source_revision'],'record_ordinal':source['record_ordinal']}
        from .structural import validate_saved
        try:validate_saved(content['review_result'],content['fact_snapshots'])
        except ValueError:raise draft_evidence.EvidenceMismatch('Source facts failed save validation') from None
        draft=uuid.uuid4().hex;now=time.time()
        db.execute('INSERT INTO drafts (draft_id,run_id,record_key,dataset_set_id,linked_record_keys,source_revisions,backend,session_id,content_json,evidence_json,version,created_at,updated_at,idempotency_key,request_hash) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
            (draft,body.run_id,run['record_key'],run['dataset_set_id'],dumps(records),dumps(revisions),run['backend'],
             run['session_id'],dumps(content),dumps(content['review_result']['evidence']),1,now,now,body.idempotency_key,request_hash))
        draft_evidence.freeze(db,draft,content['review_result']['evidence'],revisions,content['fact_snapshots'])
        event(db,body.run_id,run['record_key'],'draft_saved',{'draft_id':draft,'version':1})
    return {'draft_id':draft,'version':1,'reused':False}


@app.get('/api/drafts')
def list_drafts():
    with connect() as db:rows=list(db.execute('SELECT draft_id,record_key,content_json,version,updated_at FROM drafts ORDER BY updated_at DESC LIMIT 100'))
    return {'items':[{'draft_id':r['draft_id'],'record_key':r['record_key'],'title':json.loads(r['content_json'])['title'],
        'version':r['version'],'updated_at':r['updated_at']} for r in rows]}


@app.get('/api/drafts/{draft}')
def get_draft(draft:str):
    with connect() as db:
        row=db.execute('SELECT * FROM drafts WHERE draft_id=?',(draft,)).fetchone()
        provenance=(db.execute('SELECT run_id,build_sha,created_at,updated_at,state FROM agent_runs WHERE run_id=?',
            (row['run_id'],)).fetchone() if row else None)
        stored,storage=draft_evidence.read(db,row) if row else (None,None)
    if not row:raise HTTPException(404,detail='DRAFT_NOT_FOUND')
    result=dict(row)
    result['run_provenance']=dict(provenance) if provenance else None
    for key in ('content_json','evidence_json','linked_record_keys','source_revisions'):
        result[key.removesuffix('_json')]=json.loads(result.pop(key))
    result['evidence']=stored
    result['evidence_storage']=storage
    for key in ('request_hash','idempotency_key'):result.pop(key,None)
    return JSONResponse(result,headers={'ETag':str(row['version'])})


@app.patch('/api/drafts/{draft}')
def edit_draft(draft:str,body:dict,if_match:str|None=Header(default=None)):
    if set(body)-{'title','questions','owner','due_date'}:raise HTTPException(400,detail='IMMUTABLE_DRAFT_FIELD')
    with connect() as db:
        db.execute('BEGIN IMMEDIATE')
        row=db.execute('SELECT * FROM drafts WHERE draft_id=?',(draft,)).fetchone()
        if not row:raise HTTPException(404,detail='DRAFT_NOT_FOUND')
        if if_match!=str(row['version']):raise HTTPException(409,detail='DRAFT_VERSION_CONFLICT')
        draft_evidence.read(db,row)
        content=json.loads(row['content_json']);result=content.pop('review_result');facts=content.pop('fact_snapshots',{})
        content.update(body)
        checked=draft_content(DraftRequest(**content,idempotency_key='edit-only'))
        checked['review_result']=result
        checked['fact_snapshots']=facts
        version=row['version']+1
        db.execute('UPDATE drafts SET content_json=?,version=?,updated_at=? WHERE draft_id=?',(dumps(checked),version,time.time(),draft))
        event(db,row['run_id'],row['record_key'],'draft_updated',{'draft_id':draft,'version':version})
    return {'draft_id':draft,'version':version}


@app.get('/')
def index():return FileResponse(ROOT/'static/index.html')


app.mount('/static',StaticFiles(directory=ROOT/'static'),name='static')
