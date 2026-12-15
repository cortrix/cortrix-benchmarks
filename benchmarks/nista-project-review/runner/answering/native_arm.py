"""The native arm: one question in a fresh container with shell and file tools over the two CSV files.

Prerequisites: prepare_native.py has run, the provider relay is listening on $NATIVE_ROOT/private/provider.sock, and the native
window is open (run_answers.py opens it for the duration of a pass). The model is reached only through the per-run gateway.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import common

HERE = Path(__file__).resolve().parent
NATIVE_TIMEOUT_SECONDS = int(os.environ.get('NATIVE_TIMEOUT_SECONDS', '720'))


def native_root() -> Path:
    return Path(os.environ.get('NATIVE_ROOT', str(common.run_dir() / 'native'))).resolve()


def set_window(open_: bool, stage: str = '') -> None:
    path = native_root() / 'window.json'
    window = common.read_json(path)
    window.update(paid_calls_allowed=open_, allowed_runs=[], stage=stage)
    common.write_json(path, window)


def observations(run_id: str, out: Path, running: bool) -> tuple[set[str], set[str]]:
    immediate, deferred = set(), set()
    rows = common.ledger_rows(run_id=run_id)
    if any(r['status'] == 'unresolved_reserved' for r in rows):
        immediate.add('unresolved_charge')
    if not running and any(r['status'] == 'reserved' for r in rows):
        immediate.add('unsettled_charge_after_run')
    if common.read_lines(out / 'rejections.jsonl'):
        immediate.add('request_rejected')
    for response in common.read_lines(out / 'responses.jsonl'):
        if response.get('complete') is False or response.get('status', 200) != 200:
            immediate.add('provider_transport_failure')
        elif response.get('error') == 'CancelledError' and response.get('complete') is True and response.get('usage'):
            deferred.add('completed_response_cancelled')
        elif response.get('error'):
            immediate.add('provider_transport_failure')
    for request in common.read_lines(out / 'requests.jsonl'):
        for message in request.get('body', {}).get('messages', []):
            content = message.get('content', [])
            for block in content if isinstance(content, list) else []:
                if block.get('type') == 'tool_result' and block.get('is_error'):
                    deferred.add('tool_error_visible_to_agent')
    for event in common.read_lines(out / 'provider-stream.jsonl'):
        line = event.get('line', '')
        if line.startswith('data: ') and line != 'data: [DONE]':
            try:
                value = json.loads(line[6:])
            except ValueError:
                continue
            if value.get('delta', {}).get('stop_reason') == 'refusal' or value.get('type') == 'refusal':
                immediate.add('provider_refusal')
    return immediate, deferred


def accounting(run_id: str) -> dict:
    rows = common.ledger_rows(run_id=run_id)
    usages = [json.loads(r['usage_json']) for r in rows if r['usage_json']]
    return {'model_requests': len(rows), 'cost_upper_micros': common.ledger_total(rows),
            'input_tokens': sum(u['prompt_tokens'] for u in usages),
            'output_tokens': sum(u['completion_tokens'] for u in usages),
            'charge_statuses': [r['status'] for r in rows]}


def run_question(question: dict, label: str) -> dict:
    root = native_root()
    out = root / 'runs' / label
    assert not out.exists(), 'A question is never run twice under one label'
    tasks = root / 'tasks'
    tasks.mkdir(exist_ok=True)
    task_file = tasks / (question['question_id'] + '.txt')
    task_file.write_text(question['task'])
    process = subprocess.Popen([sys.executable, str(HERE.parent / 'native' / 'run_case.py'), '--label', label, '--task-file', str(task_file)],
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)
    immediate: set[str] = set()
    deferred: set[str] = set()
    run_id = None
    started = time.monotonic()
    container = 'pm-native-' + label.lower().replace('_', '-')
    try:
        while process.poll() is None:
            if (out / 'launch.json').exists():
                run_id = common.read_json(out / 'launch.json')['run_id']
                now, later = observations(run_id, out, True)
                immediate |= now
                deferred |= later
            if immediate or time.monotonic() - started > NATIVE_TIMEOUT_SECONDS + 20:
                immediate = immediate or {'protection_timeout'}
                subprocess.run(['docker', 'stop', '-t', '2', container], capture_output=True)
                process.terminate()
                break
            time.sleep(.5)
        process.communicate(timeout=20)
    finally:
        if process.poll() is None:
            subprocess.run(['docker', 'stop', '-t', '2', container], capture_output=True)
            process.terminate()
            process.wait(timeout=10)
        window = common.read_json(root / 'window.json')
        window['allowed_runs'] = []
        common.write_json(root / 'window.json', window)
    assert run_id, 'The native launch receipt is missing'
    raw = common.read_json(out / 'stdout.json') if (out / 'stdout.json').exists() else {}
    events = []
    for line in raw.get('stdout', '').splitlines():
        try:
            events.append(json.loads(line))
        except ValueError:
            pass
    final = [e['text'] for e in events if e.get('type') == 'final']
    now, later = observations(run_id, out, False)
    tools = [e for e in events if e.get('type') in ('tool_call', 'tool_result')]
    if any(e.get('type') == 'tool_result' and (e.get('is_error') or e.get('isError')) for e in tools):
        deferred.add('tool_error_visible_to_agent')
    packet = {'arm': 'native', 'question_id': question['question_id'], 'run_id': run_id, 'task': question['task'],
              'duration_ms': round((time.monotonic() - started) * 1000), 'exit_code': process.returncode,
              'answer': '\n\n'.join(final), 'final_event_count': len(final), 'tools': tools,
              'immediate': sorted(immediate | now), 'deferred': sorted(deferred | later), **accounting(run_id)}
    if process.returncode or not final:
        packet['deferred'] = sorted(set(packet['deferred']) | {'native_execution_anomaly'})
    return packet
