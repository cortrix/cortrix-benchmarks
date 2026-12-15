"""Pinned Core ingestion and source-bound retrieval; no generated evidence."""
import json
import os
import time
from pathlib import Path
import httpx
from .data import DATA, connect, snapshot, sha, dumps
from .evidence_policy import named_assessment_authorities
from . import trace

BASE=os.environ.get('PM_CORE_URL','http://127.0.0.1:19460').rstrip('/')


class CoverageError(RuntimeError):
    def __init__(self,message,code='PARTIAL_YEAR_COVERAGE'):
        super().__init__(message)
        self.code=code


def request(method,path,**kwargs):
    supplied_headers=dict(kwargs.pop('headers',{}))
    for attempt in range(4):
        context=trace.CURRENT.get()
        headers=dict(supplied_headers)
        if context:headers.update({'x-request-id':context[0],'x-pm-operation-id':context[1]})
        started=time.monotonic();status=None;error=None
        try:
            with httpx.Client(timeout=30,trust_env=False) as client:
                response=client.request(method,BASE+path,headers=headers,**kwargs)
            status=response.status_code
            if status>=400:error='CORE_UNAVAILABLE'
        except httpx.HTTPError:
            error='CORE_UNAVAILABLE'
            raise
        finally:
            if context:trace.record(context[0],'core',context[1],'finished',
                duration_ms=round((time.monotonic()-started)*1000),error_code=error,
                metadata={'method':method,'http_status':status,'attempt':attempt+1})
        if response.status_code!=429 or attempt==3:
            break
        delay=response.headers.get('retry-after','')
        time.sleep(min(30,float(delay)) if delay.isdigit() else 2**attempt)
    response.raise_for_status()
    return response.json()


def ensure_namespace(namespace):
    try:
        return request('GET','/api/v1/namespaces/'+namespace)
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code!=404:
            raise
    try:
        return request('POST','/api/v1/namespaces',json={'name':namespace,'embedding_model':'bge-m3',
            'chunk_strategy':{'max_tokens':512,'overlap_tokens':64},'visibility':'private'})
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code!=409:
            raise
        return request('GET','/api/v1/namespaces/'+namespace)


def ingest(record,retry_failed=False):
    fact=snapshot(record)
    with connect() as db:
        current=db.execute('SELECT * FROM ingest WHERE record_key=?',(record,)).fetchone()
    if current and current['document_sha256']!=fact['document_sha256']:
        raise ValueError('Ingest document revision mismatch')
    if current and current['state']=='completed':
        request('GET','/api/v1/documents/'+current['document_id'],params={'namespace':fact['namespace']})
        return dict(current)
    ensure_namespace(fact['namespace'])
    if current and current['state'] in ('failed','cancelled') and not retry_failed:
        raise RuntimeError('Previous ingestion failed; diagnose before explicit retry')
    task=current['task_id'] if current and current['state'] not in ('failed','cancelled') else None
    if not task:
        payload={'namespace':fact['namespace'],'filename':Path(fact['document_path']).name,
            'content':Path(fact['document_path']).read_text(),
            'metadata':{'record_key':record,'report_year':fact['report_year'],
                'source_revision':fact['source_revision'],'tags':['project:'+fact['project_key']]}}
        response=request('POST','/api/v1/documents',json=payload)
        task=response['task_id']
        with connect() as db:
            db.execute('INSERT INTO ingest VALUES (?,?,?,?,?,?) ON CONFLICT(record_key) DO UPDATE SET task_id=excluded.task_id,state=excluded.state',
                (record,fact['document_sha256'],task,response.get('document_id'),'pending',None))
    deadline=time.monotonic()+180
    while time.monotonic()<deadline:
        progress=request('GET','/api/v1/documents/tasks/'+task+'/progress')
        state=progress['status']
        (DATA.parent/'evidence'/('ingest-'+task+'.json')).write_text(dumps(progress))
        if state in ('completed','failed','cancelled'):
            with connect() as db:
                db.execute('UPDATE ingest SET state=?,document_id=?,last_error=? WHERE record_key=?',
                    (state,progress.get('document_id') or progress.get('doc_id'),None if state=='completed' else dumps(progress),record))
            if state!='completed':
                raise RuntimeError('Core ingestion failed: '+record)
            return progress
        time.sleep(1)
    raise TimeoutError('Ingest still pending; resume existing task before retrying')


def search(record,query,top_k=5,retrieval_mode='core'):
    from .baselines import MODES,retrieve
    if retrieval_mode not in MODES:raise ValueError('Unknown retrieval mode')
    if not isinstance(query,str) or not 1<=len(query)<=1000 or not isinstance(top_k,int) or not 1<=top_k<=5:
        raise ValueError('Invalid evidence query')
    fact=snapshot(record)
    with connect() as db:
        ingested=db.execute('SELECT * FROM ingest WHERE record_key=?',(record,)).fetchone()
        fields=[dict(r) for r in db.execute('SELECT * FROM narrative_fields WHERE record_key=?',(record,))]
    if not ingested or ingested['state']!='completed':
        raise CoverageError('Project evidence is not ready',code='INGEST_INCOMPLETE')
    payload={
        'query':query,'namespaces':[fact['namespace']],'top_k':top_k,'rerank':retrieval_mode!='vector',
        'route':'simple','granularity':'chunk',
        'filter':{'tags':['project:'+fact['project_key']]},'include_sources':True,
        'include_parent':retrieval_mode!='vector','parent_expand_top_k':2,'parent_max_bytes':12000,'timeout_ms':15000,
        'search_config':{'enable_vector':True,'enable_bm25':retrieval_mode=='core','enable_sparse':False}}
    response=(retrieve(fact,query,top_k,retrieval_mode) if retrieval_mode in ('fulltext','keyword')
        else request('POST','/api/v1/query',json=payload))
    meta=response.get('meta',{})
    unexpected_warnings=[warning for warning in meta.get('warnings',[]) if not (
        retrieval_mode=='vector' and warning.get('code')=='CX_WARN_RERANK_DISABLED'
        and warning.get('reason')=='rerank_disabled')]
    if response.get('error') or meta.get('coverage_ratio')!=1 or meta.get('namespaces_failed') or unexpected_warnings:
        raise CoverageError('Incomplete retrieval coverage')
    evidence=[]
    quote_bytes=0
    rejected=0
    for hit in response.get('results',[]):
        if hit.get('evidence_kind')!='chunk' or hit.get('namespace')!=fact['namespace']:
            rejected+=1
            continue
        metadata=hit.get('metadata',{})
        if (metadata.get('record_key')!=record or metadata.get('source_revision')!=fact['source_revision']
                or metadata.get('doc_id')!=ingested['document_id']):
            rejected+=1
            continue
        spans=[('child',hit.get('content',''),hit['child_id'])]
        if hit.get('parent_id') and hit.get('parent_content') and 'parent_byte_start' in metadata:
            spans.append(('parent',hit['parent_content'],hit['parent_id']))
        for field in fields:
            raw=field['verbatim_text']
            for span_kind,content,block_id in spans:
                if raw.strip() and raw.strip() in content:
                    quotes=[raw.strip()]
                elif content.strip() and content.strip() in raw:
                    quotes=[content.strip()]
                else:
                    # Parser whitespace normalization must never authorize paraphrased quotations.
                    quotes=[p.strip() for p in raw.split('\n') if len(p.strip())>=40 and p.strip() in content]
                for quote in quotes:
                    assert quote in raw and quote in content
                    item={'record_key':record,'report_year':fact['report_year'],'source_column':field['source_column'],
                        'source_revision':fact['source_revision'],'record_ordinal':fact['record_ordinal'],
                        'source_url':fact['source_url'],'quote_en':quote,'quote_sha256':sha(quote),
                        'chunk_id':hit['child_id'],'source_block_id':block_id,'source_span':span_kind,
                        'evidence_kind':'chunk','score':hit.get('score')}
                    item['evidence_id']=sha(dumps([record,field['source_column'],quote]))[:32]
                    if field['source_column']=='Departmental Commentary on Delivery Confidence Assessment Rating':
                        item['authority_names_in_source_column']=named_assessment_authorities(raw)
                    if not any(v['evidence_id']==item['evidence_id'] for v in evidence):
                        # The generator receives the same maximum evidence budget for every path.
                        size=len(quote.encode())
                        if quote_bytes+size<=16000:
                            evidence.append(item)
                            quote_bytes+=size
    return {'evidence':evidence,'warnings':['Unverified source hits were excluded'] if rejected else [],
        'meta':meta,'retrieved_chunk_count':len(response.get('results',[]))}


if __name__=='__main__':
    import argparse
    import concurrent.futures
    import fcntl
    parser=argparse.ArgumentParser()
    parser.add_argument('--retry-failed',action='store_true')
    parser.add_argument('--full',action='store_true')
    args=parser.parse_args()
    lock=(DATA/'ingestion.lock').open('w')
    fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    with connect() as db:
        records=[r[0] for r in db.execute('SELECT record_key FROM project_snapshot ORDER BY record_key')]
    if not args.full and len(records)>3:
        raise RuntimeError('Full ingestion requires the explicit full flag')
    errors=[]
    def one(record):
        try:
            result=ingest(record,args.retry_failed)
            return {'record_key':record,'status':'completed','result':result}
        except Exception as exc:
            return {'record_key':record,'status':'incomplete','error_type':type(exc).__name__,'message':str(exc)}
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        for result in pool.map(one,records):
            print(dumps(result),flush=True)
            if result['status']!='completed':
                errors.append(result)
    with connect() as db:
        manifest=[dict(r) for r in db.execute('''SELECT i.*,p.namespace,p.document_path,p.report_year,p.project_key
          FROM ingest i JOIN project_snapshot p USING(record_key) ORDER BY p.record_key''')]
        counts={r[0]:r[1] for r in db.execute('''SELECT p.report_year,COUNT(*) FROM project_snapshot p
          JOIN ingest i USING(record_key) WHERE i.state='completed' AND i.document_sha256=p.document_sha256
          GROUP BY p.report_year''')}
        if args.full and not errors and counts=={'2024-25':213,'2025-26':189}:
            db.execute('UPDATE dataset_sets SET published=1')
    (DATA/'ingest-manifest.jsonl').write_text(''.join(dumps(row)+'\n' for row in manifest))
    summary={'counts':counts,'errors':errors,'full_published':args.full and not errors and counts=={'2024-25':213,'2025-26':189}}
    (DATA.parent/'evidence/ingest-summary.json').write_text(dumps(summary))
    print(dumps(summary),flush=True)
    if errors or (args.full and not summary['full_published']):
        raise SystemExit(1)
