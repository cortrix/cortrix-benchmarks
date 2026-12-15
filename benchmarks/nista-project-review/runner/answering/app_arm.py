"""The Cortrix arm: one question through the application's agent, tools and model proxy.

The application service (`python -m pm_mvp serve`), the model proxy (`python -m pm_mvp proxy`) and the Cortrix server must be
running. This module creates a run context for the question's records in the application database, starts the application's
own worker process for it (the same adapter the web service uses) and collects the result, the tool events and the spend
ledger rows of that run. The worker is given the question text verbatim.
"""
from __future__ import annotations

import asyncio
import json
import re
import time
from pathlib import Path

import common

common.use_application()
from pm_mvp.adapters import DshAdapter  # noqa: E402
from pm_mvp.data import connect  # noqa: E402
from pm_mvp.gateway import create_context  # noqa: E402
from pm_mvp import structural  # noqa: E402


def record_keys(question: dict) -> list[str]:
    """The snapshots the question may read: the requested project and year, or the available years when a year is absent."""
    with connect() as db:
        records = []
        for project in question['project_ids']:
            rows = db.execute('SELECT record_key,report_year FROM project_snapshot WHERE external_id=? ORDER BY report_year', (project,)).fetchall()
            requested = [r for r in rows if r['report_year'] in question['reporting_years']]
            # An unavailable requested year exposes only the years that exist; the task text still asks for the absent year.
            records.extend(r['record_key'] for r in (requested or rows))
        if not question['project_ids']:
            matches = re.findall(r'source nista-(202[45]-2[56])\.csv, data row (\d+)', question['task'])
            assert len(matches) == 1, 'The task names neither a project nor a source row'
            year, ordinal = matches[0]
            records = [r[0] for r in db.execute('SELECT record_key FROM project_snapshot WHERE report_year=? AND record_ordinal=?', (year, int(ordinal)))]
        assert records and len(records) == len(set(records)), f"No unique snapshots for {question['question_id']}"
        return records


def observations(run_id: str, running: bool) -> tuple[set[str], set[str]]:
    """Anomalies of one run: `immediate` ones stop the benchmark, `deferred` ones are recorded with the answer."""
    immediate, deferred = set(), set()
    rows = common.ledger_rows(run_id=run_id)
    if any(r['status'] == 'unresolved_reserved' for r in rows):
        immediate.add('unresolved_charge')
    if not running and any(r['status'] == 'reserved' for r in rows):
        immediate.add('unsettled_charge_after_run')
    with connect() as db:
        events = [dict(r) for r in db.execute('SELECT layer,phase,error_code FROM request_events WHERE request_id=?', (run_id,))]
        tool_errors = [dict(r) for r in db.execute('SELECT tool_name,error FROM tool_events WHERE run_id=? AND error IS NOT NULL', (run_id,))]
    if any(r['phase'] == 'rejected' for r in events):
        immediate.add('request_rejected')
    if any(r['layer'] == 'llm' and r['phase'] == 'finished' and r['error_code'] for r in events):
        immediate.add('provider_transport_failure')
    if tool_errors:
        deferred.add('tool_error_visible_to_agent')
    data = common.pm_data_dir()
    if any(e.get('run_id') == run_id and e.get('stream_complete') is False for e in common.read_lines(data / 'model-events.jsonl')):
        immediate.add('provider_incomplete_stream')
    if any(e.get('run_id') == run_id for e in common.read_lines(data / 'provider-errors.jsonl')):
        immediate.add('provider_transport_failure')
    return immediate, deferred


def accounting(run_id: str) -> dict:
    rows = common.ledger_rows(run_id=run_id)
    usages = [json.loads(r['usage_json']) for r in rows if r['usage_json']]
    return {'model_requests': len(rows), 'cost_upper_micros': common.ledger_total(rows),
            'input_tokens': sum(u['prompt_tokens'] for u in usages),
            'output_tokens': sum(u['completion_tokens'] for u in usages),
            'charge_statuses': [r['status'] for r in rows]}


async def run_question(question: dict, out: Path) -> dict:
    keys = record_keys(question)
    run_id, token = create_context(keys, retrieval_mode='core')
    out.mkdir(parents=True, exist_ok=True)
    adapter = DshAdapter()
    process, payload = await adapter.start_run(run_id, {
        'run_id': run_id, 'tool_token': token, 'question_id': 'general_review', 'task_en': question['task'],
        'allowed_records': keys, 'comparison': len(question['reporting_years']) > 1})
    task = asyncio.create_task(process.communicate(payload))
    started = time.monotonic()
    immediate: set[str] = set()
    deferred: set[str] = set()
    try:
        while not task.done():
            now, later = observations(run_id, True)
            immediate |= now
            deferred |= later
            if immediate or time.monotonic() - started > structural.RUN_TIMEOUT_SECONDS + 5:
                immediate = immediate or {'protection_timeout'}
                await adapter.cancel(process)
                break
            await asyncio.sleep(.5)
        stdout, stderr = await task
    finally:
        await adapter.cancel(process)
    (out / 'stdout.txt').write_bytes(stdout)
    (out / 'stderr.txt').write_bytes(stderr)
    result = {}
    try:
        result = json.loads(stdout.decode().strip().splitlines()[-1])
    except (ValueError, IndexError):
        deferred.add('missing_application_result')
    now, later = observations(run_id, False)
    immediate |= now
    deferred |= later
    with connect() as db:
        tools = [dict(r) for r in db.execute('SELECT tool_name,error,duration_ms FROM tool_events WHERE run_id=?', (run_id,))]
    packet = {'arm': 'cortrix', 'question_id': question['question_id'], 'run_id': run_id, 'task': question['task'],
              'record_keys': keys, 'exit_code': process.returncode,
              'duration_ms': round((time.monotonic() - started) * 1000), 'result': result, 'tool_calls': tools,
              'immediate': sorted(immediate), 'deferred': sorted(deferred), **accounting(run_id)}
    if process.returncode or result.get('state') not in ('completed', 'insufficient_evidence'):
        packet['deferred'] = sorted(set(packet['deferred']) | {'application_execution_anomaly'})
    return packet
