"""Operator entry points; the browser remains the business entry point."""
import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

from .settings import APP_URL


def main():
    parser=argparse.ArgumentParser(prog='python -m pm_mvp')
    commands=parser.add_subparsers(dest='command',required=True)
    commands.add_parser('doctor')
    prepare=commands.add_parser('prepare')
    prepare.add_argument('--source',type=Path,required=True)
    prepare.add_argument('--report-year',choices=['2024-25','2025-26'],required=True)
    ingest=commands.add_parser('ingest')
    selection=ingest.add_mutually_exclusive_group(required=True)
    selection.add_argument('--limit',type=int,choices=[3])
    selection.add_argument('--all',action='store_true')
    ingest.add_argument('--retry-failed',action='store_true')
    serve=commands.add_parser('serve')
    serve.add_argument('--host',choices=['127.0.0.1'],default='127.0.0.1')
    serve.add_argument('--port',type=int,default=int(os.environ.get('PM_APP_PORT','8846')))
    proxy=commands.add_parser('proxy',help='run the model proxy (the only process that holds DEEPSEEK_API_KEY)')
    proxy.add_argument('--host',choices=['127.0.0.1'],default='127.0.0.1')
    proxy.add_argument('--port',type=int,default=int(os.environ.get('PM_PROXY_PORT','8847')))
    args=parser.parse_args()
    root=Path(__file__).resolve().parents[1]
    if args.command=='doctor':
        import httpx
        with httpx.Client(timeout=10,trust_env=False) as client:
            response=client.get(APP_URL+'/api/health');response.raise_for_status()
            health=response.json()
        print(json.dumps({'health':health,'data_writes':0,'generation_calls':0}))
        return 0 if health.get('ready') else 1
    if args.command=='prepare':
        from .data import DATA,SOURCES,sha,normalize
        content=args.source.read_bytes()
        if sha(content)!=SOURCES[args.report_year]['sha256']:raise ValueError('Source revision mismatch')
        DATA.mkdir(parents=True,exist_ok=True)
        destination=DATA/f'nista-{args.report_year}.csv'
        if destination.exists():
            if sha(destination.read_bytes())!=sha(content):raise ValueError('Existing source must not be overwritten')
        else:
            with destination.open('xb') as file:file.write(content)
        print(json.dumps(normalize(report_year=args.report_year)))
        return 0
    if args.command=='ingest':
        if args.all:
            command=[sys.executable,'-m','pm_mvp.core','--full']
            if args.retry_failed:command.append('--retry-failed')
            return subprocess.run(command,cwd=root).returncode
        import fcntl
        from .data import DATA,connect,dumps
        from .core import ingest as ingest_record
        with (DATA/'ingestion.lock').open('w') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            with connect() as db:
                pair=db.execute("""SELECT a.record_key,b.record_key FROM project_snapshot a JOIN project_snapshot b
                    ON a.external_id=b.external_id WHERE a.external_id IS NOT NULL AND a.report_year='2024-25'
                    AND b.report_year='2025-26' ORDER BY a.external_id LIMIT 1""").fetchone()
                third=(db.execute("SELECT record_key FROM project_snapshot WHERE report_year='2025-26' AND record_key<>? ORDER BY record_key LIMIT 1",(pair[1],)).fetchone() if pair else None)
            if not pair or not third:raise RuntimeError('Prepare both annual sources before the three-record trial ingestion')
            records=[pair[0],pair[1],third[0]]
            for record in records:
                ingest_record(record,args.retry_failed)
                print(dumps({'record_key':record,'state':'completed'}),flush=True)
        return 0
    if args.command=='serve':
        import secrets
        import uvicorn
        from .data import DATA
        DATA.mkdir(parents=True,exist_ok=True)
        access=DATA/'access-token'
        if not access.exists():
            descriptor=os.open(access,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
            with os.fdopen(descriptor,'w') as file:file.write(secrets.token_urlsafe(24))
            print('Created the workbench access token at '+str(access),file=sys.stderr)
        uvicorn.run('pm_mvp.app:app',host=args.host,port=args.port,access_log=False)
        return 0
    import secrets
    from .data import DATA
    DATA.mkdir(parents=True,exist_ok=True)
    token_path=DATA/'proxy-token'
    if not token_path.exists():
        descriptor=os.open(token_path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
        with os.fdopen(descriptor,'w') as file:file.write(secrets.token_hex(24))
    os.environ['PM_PROXY_TOKEN']=token_path.read_text().strip()
    if not os.environ.get('DEEPSEEK_API_KEY'):raise RuntimeError('DEEPSEEK_API_KEY must be set for the proxy process')
    import uvicorn
    uvicorn.run('pm_mvp.model_proxy:app',host=args.host,port=args.port,access_log=False)
    return 0


if __name__=='__main__':
    try:raise SystemExit(main())
    except Exception as exc:
        print(json.dumps({'ok':False,'error_type':type(exc).__name__}),file=sys.stderr)
        raise SystemExit(1)
