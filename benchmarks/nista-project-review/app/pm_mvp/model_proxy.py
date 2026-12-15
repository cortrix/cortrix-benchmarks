"""Loopback-only provider gateway with a persistent spending guard."""
import json
import os
import time
import uuid
import re
import asyncio
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlsplit
import httpx
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, StreamingResponse
from .budget import Ledger, BudgetExceeded
from .response_format import original_task
from . import trace
from . import structural

DATA = Path(os.environ.get('PM_DATA_DIR', 'pm-data')).resolve()
ledger = Ledger(DATA/'budget.sqlite')
RESPONSE_POLICY='n2-application-facts-and-grounded-judgments'
FINAL_REASONING_EFFORT='low'
FINAL_INSTRUCTION='''Evidence collection is finished. Answer the original task now; no tools or new plan.
Check evidence internally; never print the check or any preamble. Emit only the requested JSON.
Use at most three Chinese claims, two unknowns and two suggested questions. These are maxima, not quotas.
Cover all directly relevant enumerated factors; combine related factors. Omit unrelated details.

Grounding: each claim has only kind, text_zh, evidence_ids, fact_refs. Cite every factual clause with
that claim's own references. Copy table fact_refs exactly; cite narrative columns only by evidence_ids.
Purpose, planned work and transfers do not establish completion: cite the explicit completion statement.
Keep original scope, remaining scope and receiving-tranche work distinct. Transferred original work
does not prove the entire original scope was completed. Planned does not mean approved or achieved.

Amounts: copy narrative currency expressions exactly, character-for-character; no conversion or added
multiplier. For tables, retain the currency and unit from the exact cited financial column. Do not use
Chinese multiplier units. Currency, multiplier and price basis are separate: £ identifies GBP, m means
millions, bn means billions. An unknown price basis never makes an explicit currency or multiplier unknown.
An amount without a suffix stays literal. Do not borrow a unit from an adjacent amount. Percentages have
no price basis. Do not calculate growth, date intervals or causality; quote disclosed qualifications.
literal_money annotations describe the source's exact currency notation, not a financial correction.
Their explicit suffix and literal multiplier are known facts, never unknowns. An unknown intended
reporting scale or price basis does not make the literal currency or explicit suffix unknown.

Attribution: table ratings and narrative explanations remain separate. Retain explicitly named DCA
authorities (full names count: Infrastructure Project(s) Authority=IPA; Senior Responsible Owner=SRO).
authority_names_in_source_column lists names present in that year's original column. If empty, say
部门评述中的DCA; do not invent SRO or IPA attribution. Unnamed means neither proven same nor different.
For an unnamed narrative, never write that its reasons explain the table SRO rating. Say separately
"表格SRO评级为...；部门评述中的DCA为..." without "该评级" linking their identities.
Never carry authority or facts across years. Blank table ratings do not erase named narrative assessments.

Dates: conflicting fields in one snapshot are not automatically a historical change. An ambiguous slash
expression may be a reporting period; do not expand it into a completion date. An activity's date is
not a receiving tranche's deadline. Preserve ambiguous language rather than manufacture a conflict.
If a passage explicitly labels a planned completion date, its meaning is disclosed. A different table
date can leave the relationship or authoritative baseline unexplained; it does not erase that meaning.

References: a reference to a rating field supports that rating, not the department or any other cell.
When a claim names a department as a fact, include its exact Department fact_ref; otherwise omit that
unrequested detail. Each referenced field must actually support the adjoining factual clause.
Translate capacity as capacity: additional prison places are additional places for prisoners, not
additional prison establishments. A completed capacity expansion does not complete unrelated work.

Unknowns/questions: first check whether the cited facts already answer them. Do not deny known amounts,
units, authority names or completed work. For comparisons, name the specific year and subject of every
unknown. Only include uncertainty relevant to the original task; otherwise return empty arrays. Do not
invent reporting duties for blank optional fields, audit findings, failure probabilities or absolute safety.
Use the required Chinese terminology and close every JSON array and object.'''


@asynccontextmanager
async def lifespan(application):
    # Reuse verified TLS connections across the bounded model rounds.
    application.state.provider=httpx.AsyncClient(timeout=httpx.Timeout(90,connect=10),
        limits=httpx.Limits(max_connections=8,max_keepalive_connections=4,keepalive_expiry=60),trust_env=False)
    application.state.provider_check={'at':0,'ready':False}
    application.state.check_lock=asyncio.Lock()
    try:yield
    finally:await application.state.provider.aclose()


app = FastAPI(docs_url=None, redoc_url=None,lifespan=lifespan)


@app.middleware('http')
async def route_audit(request: Request, call_next):
    response=await call_next(request)
    if response.status_code>=400:
        with (DATA/'proxy-route-errors.jsonl').open('a') as f:
            f.write(json.dumps({'path':request.url.path,'status':response.status_code,'at':time.time()})+'\n')
    return response


async def provider_ready(application):
    async with application.state.check_lock:
        cached=application.state.provider_check
        if time.monotonic()-cached['at']<30:return cached['ready']
        ready=False
        try:
            base=os.environ.get('DEEPSEEK_BASE_URL','https://api.deepseek.com/v1').rstrip('/').removesuffix('/v1')
            if urlsplit(base).scheme!='https' or urlsplit(base).hostname!='api.deepseek.com':return False
            response=await application.state.provider.get(base+'/models',
                headers={'Authorization':'Bearer '+os.environ['DEEPSEEK_API_KEY']},timeout=5)
            ready=response.status_code==200 and any(m.get('id')=='deepseek-flash' for m in response.json().get('data',[]))
        except Exception as exc:
            with (DATA/'provider-errors.jsonl').open('a') as f:
                f.write(json.dumps({'phase':'nonbillable_preflight','error_type':type(exc).__name__,'at':time.time()})+'\n')
        application.state.provider_check={'at':time.monotonic(),'ready':ready}
        return ready


@app.get('/health')
async def health(request:Request):
    return {'ready':await provider_ready(request.app), 'budget':ledger.snapshot()}


@app.get('/v1/models')
def models():
    return {'object':'list', 'data':[{'id':'deepseek-flash','object':'model','owned_by':'deepseek'}]}


@app.post('/v1/chat/completions')
@app.post('/anthropic/v1/messages')
@app.post('/v1/messages')
@app.post('/v1/anthropic/v1/messages')
async def completions(request: Request):
    messages_protocol=request.url.path.endswith('/messages')
    token = os.environ.get('PM_PROXY_TOKEN')
    authorization = request.headers.get('authorization') or 'Bearer '+request.headers.get('x-api-key','')
    prefix = 'Bearer '+(token or '')+'.'
    run_id = authorization[len(prefix):] if authorization.startswith(prefix) else ''
    if not token or not re.fullmatch('[a-f0-9]{32}',run_id):
        return JSONResponse({'error':{'message':'Proxy authorization required'}},status_code=401)
    body = await request.json()
    if body.get('model') != 'deepseek-flash':
        return JSONResponse({'error':{'message':'Model is not enabled'}},status_code=400)
    tools = sorted((tool.get('name','') if messages_protocol else tool.get('function',{}).get('name','')) for tool in body.get('tools',[]))
    expected = sorted(['get_project_facts','list_project_snapshots','search_project_evidence','get_source_excerpt'])
    if tools != expected:
        with (DATA/'tool-whitelist-rejections.jsonl').open('a') as f:
            f.write(json.dumps({'run_id':run_id,'offered_tools':tools})+'\n')
        return JSONResponse({'error':{'message':'Business tool whitelist mismatch'}},status_code=403)
    if messages_protocol and any('type' in tool for tool in body.get('tools',[])):
        return JSONResponse({'error':{'message':'Server tools are not permitted'}},status_code=403)
    maximum = body.get('max_tokens', body.get('max_completion_tokens',8192))
    if not isinstance(maximum,int) or not 1 <= maximum <= 8192:
        return JSONResponse({'error':{'message':'Output token limit exceeded'}},status_code=400)
    body.pop('max_completion_tokens',None)
    body['max_tokens']=maximum
    streaming=bool(body.get('stream'))
    if streaming and not messages_protocol:
        body['stream_options']={'include_usage':True}
    if not await provider_ready(request.app):
        trace.record(run_id,'llm',uuid.uuid4().hex,'rejected',error_code='MODEL_UNAVAILABLE',metadata={'model':'deepseek-flash'})
        return JSONResponse({'error':{'message':'Provider connectivity check failed','code':'PROVIDER_UNAVAILABLE'}},status_code=503)
    request_id=uuid.uuid4().hex
    try:
        # Messages compatibility may raise max_tokens for some clients; reserve the full context bound.
        ledger.reserve(request_id,run_id,1_000_000 if messages_protocol else maximum,max_requests=3)
    except BudgetExceeded as exc:
        rounds='round limit' in str(exc)
        trace.record(run_id,'llm',request_id,'rejected',error_code='MODEL_ROUND_LIMIT' if rounds else 'BUDGET_EXCEEDED',
            metadata={'model':'deepseek-flash'})
        return JSONResponse({'error':{'message':'Model round limit exceeded' if rounds else 'CNY budget exhausted',
            'code':'MODEL_ROUND_LIMIT' if rounds else 'BUDGET_EXCEEDED'}},status_code=429 if rounds else 402)
    model_round=ledger.request_ordinal(request_id)
    if model_round>=2:
        # The draft and same-session review share the persistent three-request cap.
        body['tool_choice']={'type':'none'} if messages_protocol else 'none'
        body['thinking']={'type':'enabled'}
        if messages_protocol:
            body['output_config']={'effort':FINAL_REASONING_EFFORT}
            body.pop('reasoning_effort',None)
        else:
            body['reasoning_effort']=FINAL_REASONING_EFFORT
            body.pop('output_config',None)
        body.pop('temperature',None)
        # Put the final-turn instruction after tool results so the model does not
        # interpret the original multi-round plan as a request to start again.
        messages=body.setdefault('messages',[])
        focus=original_task(messages)
        structural_output=structural.enabled_run(run_id)
        instruction=structural.ANSWER_STAGE_INSTRUCTION if structural_output else FINAL_INSTRUCTION
        messages.append({'role':'user','content':instruction+
            ('\nOriginal task to answer, without unrelated topics: '+focus if focus else '')+
            '\n中文术语必须准确：Whole Life Cost(s)＝全生命周期成本，不能写全年成本或全年费用；'
            'underspend＝支出低于预算，不能写预算减少；operator re-competition＝运营商重新招标。'
            '表格评级为空只能写“表格栏为空”，不能推出该年度原文没有评级；若该年度叙述明确提及评级机构，须保留这一事实，未知项也不得否定它。'
            '金额价格基期只属于对应金额列，百分比没有价格基期；不要把二者合写为共同价格口径。'
            '叙述的金额原样照录，不能用表格中的单位补齐叙述缺失的单位；可分别引用并指出口径待确认。'})
        if structural_output:
            messages[-1]['content']=instruction+('\nOriginal task: '+focus if focus else '')
        if model_round==3:
            messages[-1]['content']+=('\nThis is the final source review. Check each relational inference, gap and question against its own cited original tool results. Do not restate source facts or treat the draft as evidence. Emit the complete corrected new-schema JSON.' if structural_output else
                '\nThis is the final source review, not a fresh answer. Audit the previous draft against the original tool results. Correct every unsupported clause, date, number or reference in every array. Do not treat draft statements as evidence. Emit only the complete corrected JSON.')
    base=os.environ.get('DEEPSEEK_BASE_URL','https://api.deepseek.com/v1').rstrip('/')
    if urlsplit(base).scheme!='https':
        ledger.settle(request_id,None)
        return JSONResponse({'error':{'message':'Invalid provider endpoint'}},status_code=503)
    base=base.removesuffix('/v1')
    endpoint=base+('/anthropic/v1/messages' if messages_protocol else '/v1/chat/completions')
    client=request.app.state.provider
    started=time.time()
    trace.record(run_id,'llm',request_id,'started',metadata={'model':'deepseek-flash','model_round':model_round})
    with (DATA/'model-requests.jsonl').open('a') as f:
        f.write(json.dumps({'request_id':request_id,'run_id':run_id,'model':body['model'],
            'model_round':model_round,'tool_choice':body.get('tool_choice'),
            'response_policy':RESPONSE_POLICY,
            'tools':tools,'reasoning_effort':body.get('reasoning_effort'),
            'output_config':body.get('output_config'),'protocol':'messages' if messages_protocol else 'chat_completions',
            'original_task_repeated':bool(focus) if model_round>=2 else False,
            'temperature':body.get('temperature'),
            'thinking':body.get('thinking'),'max_tokens':maximum,'at':started})+'\n')
    try:
        upstream=await client.send(client.build_request('POST',endpoint,json=body,
            headers={'Authorization':'Bearer '+os.environ['DEEPSEEK_API_KEY']}),stream=True)
        if upstream.status_code!=200:
            ledger.settle(request_id,None)
            trace.record(run_id,'llm',request_id,'finished',duration_ms=round((time.time()-started)*1000),
                error_code='MODEL_UNAVAILABLE',metadata={'model':'deepseek-flash','http_status':upstream.status_code})
            with (DATA/'provider-errors.jsonl').open('a') as f:
                f.write(json.dumps({'request_id':request_id,'run_id':run_id,'status':upstream.status_code,'at':time.time()})+'\n')
            await upstream.aclose()
            return JSONResponse({'error':{'message':'Provider request failed','code':'PROVIDER_ERROR'},'request_id':request_id},status_code=502)
    except Exception as exc:
        request.app.state.provider_check={'at':0,'ready':False}
        ledger.settle(request_id,None)
        trace.record(run_id,'llm',request_id,'finished',duration_ms=round((time.time()-started)*1000),
            error_code='LLM_TIMEOUT' if isinstance(exc,httpx.TimeoutException) else 'MODEL_UNAVAILABLE',metadata={'model':'deepseek-flash'})
        with (DATA/'provider-errors.jsonl').open('a') as f:
            f.write(json.dumps({'request_id':request_id,'run_id':run_id,'error_type':type(exc).__name__,
                'cause_type':type(exc.__cause__).__name__ if exc.__cause__ else None,
                'duration_ms':round((time.time()-started)*1000),'at':time.time()})+'\n')
        return JSONResponse({'error':{'message':'Provider unavailable','code':'PROVIDER_UNAVAILABLE'},'request_id':request_id},status_code=503)
    if not streaming:
        usage=None;error=None
        try:
            payload=json.loads(await upstream.aread())
            usage=normalize_usage(payload.get('usage'),messages_protocol)
            return JSONResponse(payload,headers={'x-pm-request-id':request_id})
        except Exception as exc:
            error='LLM_TIMEOUT' if isinstance(exc,httpx.TimeoutException) else 'MODEL_UNAVAILABLE'
            return JSONResponse({'error':{'message':'Provider response incomplete','code':error},'request_id':request_id},status_code=503)
        finally:
            ledger.settle(request_id,usage)
            trace.record(run_id,'llm',request_id,'finished',duration_ms=round((time.time()-started)*1000),error_code=error,
                metadata={'model':'deepseek-flash',**usage_metadata(usage)})
            await upstream.aclose()

    async def relay():
        usage=None
        complete=False
        response_model=None
        response_id=None
        event_counts={}
        delta_chars={}
        error=None
        try:
            async for line in upstream.aiter_lines():
                if line=='data: [DONE]':
                    complete=True
                if line.startswith('data: ') and line[6:]!='[DONE]':
                    try:
                        event=json.loads(line[6:])
                        event_type=event.get('type','chat_chunk')
                        event_counts[event_type]=event_counts.get(event_type,0)+1
                        delta=event.get('delta',{})
                        if isinstance(delta,dict):
                            for key in ('text','thinking','partial_json'):
                                if isinstance(delta.get(key),str):delta_chars[key]=delta_chars.get(key,0)+len(delta[key])
                        if messages_protocol:
                            if event.get('type')=='message_start':
                                response_model=event.get('message',{}).get('model')
                                response_id=event.get('message',{}).get('id')
                            if event.get('type')=='message_stop':
                                complete=True
                            if event.get('type')=='message_delta' and event.get('usage'):
                                usage=normalize_usage(event['usage'],True)
                        else:
                            response_model=event.get('model',response_model)
                            response_id=event.get('id',response_id)
                            if event.get('usage'):usage=event['usage']
                    except (ValueError,TypeError):pass
                yield (line+'\n').encode()
        except Exception as exc:
            error='LLM_TIMEOUT' if isinstance(exc,httpx.TimeoutException) else 'MODEL_UNAVAILABLE'
            raise
        finally:
            ledger.settle(request_id,usage if complete else None)
            trace.record(run_id,'llm',request_id,'finished',duration_ms=round((time.time()-started)*1000),
                error_code=error or (None if complete else 'MODEL_UNAVAILABLE'),
                metadata={'model':'deepseek-flash','stream_complete':complete,
                    **usage_metadata(usage)})
            await upstream.aclose()
            DATA.mkdir(parents=True,exist_ok=True)
            # Never log provider headers, prompt bodies, or raw session content.
            with (DATA/'model-events.jsonl').open('a') as f:
                f.write(json.dumps({'request_id':request_id,'run_id':run_id,'model':'deepseek-flash',
                    'response_model':response_model,'response_id':response_id,'stream_complete':complete,
                    'duration_ms':round((time.time()-started)*1000),'usage':usage,
                    'event_counts':event_counts,'delta_chars':delta_chars})+'\n')
    return StreamingResponse(relay(),media_type='text/event-stream',headers={'x-pm-request-id':request_id})


def normalize_usage(usage,messages_protocol):
    if not messages_protocol or not isinstance(usage,dict):
        return usage
    keys=('input_tokens','cache_read_input_tokens','cache_creation_input_tokens')
    if not isinstance(usage.get('input_tokens'),int) or not isinstance(usage.get('output_tokens'),int):
        return None
    return {'prompt_tokens':sum(usage.get(k,0) for k in keys),
        'completion_tokens':usage['output_tokens'],'provider_usage':usage}


def usage_metadata(usage):
    if not isinstance(usage,dict):return {}
    return {key:usage[key] for key in ('prompt_tokens','completion_tokens')
        if isinstance(usage.get(key),int) and not isinstance(usage[key],bool) and usage[key]>=0}
