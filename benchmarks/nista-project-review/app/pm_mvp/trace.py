"""Safe operation spans sharing the immutable application run as request_id."""
from contextlib import contextmanager
from contextvars import ContextVar
import json
import re
import time
import uuid
from .data import connect,dumps
from .errors import MESSAGES

CURRENT=ContextVar('pm_trace',default=None)
LAYERS={'application','sql','core','tool','llm','draft'}
METADATA={'operation','method','http_status','attempt','model','model_round','prompt_tokens',
    'completion_tokens','stream_complete','evidence_count','tool_call_id','draft_id','version'}


def setup(db):
    # execute, not executescript: preserve the caller's transaction boundary.
    db.execute('''CREATE TABLE IF NOT EXISTS request_events (
      event_id TEXT PRIMARY KEY, request_id TEXT NOT NULL, operation_id TEXT NOT NULL,
      layer TEXT NOT NULL, phase TEXT NOT NULL, occurred_at REAL NOT NULL,
      duration_ms INTEGER, error_code TEXT, source_versions TEXT NOT NULL, metadata TEXT NOT NULL)''')
    db.execute('CREATE INDEX IF NOT EXISTS request_events_request ON request_events(request_id,occurred_at)')


def source_versions(db,run):
    tables={r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    context=None
    if 'agent_runs' in tables:
        context=db.execute('SELECT allowed_records FROM agent_runs WHERE run_id=?',(run,)).fetchone()
    if context is None and 'tool_context' in tables:
        context=db.execute('SELECT allowed_records FROM tool_context WHERE run_id=?',(run,)).fetchone()
    if context is None or 'project_snapshot' not in tables:return {}
    versions={}
    for record in json.loads(context[0]):
        row=db.execute('SELECT source_revision FROM project_snapshot WHERE record_key=?',(record,)).fetchone()
        if row:versions[record]=row[0]
    return versions


def record(run,layer,operation_id,phase,*,duration_ms=None,error_code=None,metadata=None,db=None):
    if not re.fullmatch(r'[a-f0-9]{32}',run) or not re.fullmatch(r'[a-f0-9]{32}',operation_id):
        raise ValueError('Invalid trace identity')
    if layer not in LAYERS or phase not in {'started','finished','rejected'}:
        raise ValueError('Invalid trace stage')
    metadata=metadata or {}
    if set(metadata)-METADATA:raise ValueError('Unapproved trace metadata')
    if error_code and error_code not in MESSAGES:error_code='HTTP_ERROR'
    def append(connection):
        setup(connection)
        connection.execute('INSERT INTO request_events VALUES (?,?,?,?,?,?,?,?,?,?)',
            (uuid.uuid4().hex,run,operation_id,layer,phase,time.time(),duration_ms,error_code,
             dumps(source_versions(connection,run)),dumps(metadata)))
    if db is not None:append(db)
    else:
        with connect() as connection:append(connection)


@contextmanager
def bind(run,operation_id):
    token=CURRENT.set((run,operation_id))
    try:yield
    finally:CURRENT.reset(token)


def latest_failure(run,layer):
    with connect() as db:
        setup(db)
        row=db.execute("SELECT error_code FROM request_events WHERE request_id=? AND layer=? AND phase IN ('finished','rejected') ORDER BY occurred_at DESC,rowid DESC LIMIT 1",(run,layer)).fetchone()
    return row[0] if row else None
