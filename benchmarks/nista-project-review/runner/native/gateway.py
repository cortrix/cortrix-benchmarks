"""Transport and accounting only: no business prompts, tools, retrieval or answer correction.

One gateway process serves one native run. It listens on a Unix socket inside the run directory, forwards model requests to the
provider relay (the only process that holds the provider key), reserves and settles every request in the spend ledger of the
application, and records every request and response verbatim in the run directory.
"""
import argparse
import asyncio
from contextlib import asynccontextmanager
import json
import os
import sys
from pathlib import Path
import time
import uuid
import httpx
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, StreamingResponse
import uvicorn
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import common  # noqa: E402
from billing import Billing, normalize_usage  # noqa: E402

parser = argparse.ArgumentParser()
parser.add_argument('--run-dir', required=True)
parser.add_argument('--run-id', required=True)
parser.add_argument('--probe', action='store_true')
args = parser.parse_args()
root = Path(os.environ.get('NATIVE_ROOT', str(common.run_dir()/'native'))).resolve()
out = Path(args.run_dir)
billing = Billing(root/'window.json')


def append(name, value):
    with (out/name).open('a') as f:
        f.write(json.dumps(value, ensure_ascii=False) + '\n')


@asynccontextmanager
async def lifespan(app):
    app.state.client = httpx.AsyncClient(transport=httpx.AsyncHTTPTransport(uds=str(root/'private/provider.sock')),
        timeout=httpx.Timeout(150, connect=10), trust_env=False)
    try:
        yield
    finally:
        await app.state.client.aclose()


app = FastAPI(docs_url=None, redoc_url=None, lifespan=lifespan)
probe_round = 0


def probe_response(plan):
    async def stream():
        def encode(kind, value):
            return ('event: '+kind+'\ndata: '+json.dumps({'type': kind, **value})+'\n\n').encode()
        yield encode('message_start', {'message': {'id': 'probe-message', 'type': 'message',
            'role': 'assistant', 'model': 'deepseek-flash', 'content': [], 'stop_reason': None,
            'stop_sequence': None, 'usage': {'input_tokens': 0, 'output_tokens': 0}}})
        for index, call in enumerate(plan):
            yield encode('content_block_start', {'index': index,
                'content_block': {'type': 'tool_use', 'id': 'probe-tool-'+str(index), 'name': call['name'], 'input': {}}})
            yield encode('content_block_delta', {'index': index,
                'delta': {'type': 'input_json_delta', 'partial_json': json.dumps(call['input'])}})
            yield encode('content_block_stop', {'index': index})
        if not plan:
            yield encode('content_block_start', {'index': 0, 'content_block': {'type': 'text', 'text': ''}})
            yield encode('content_block_delta', {'index': 0,
                'delta': {'type': 'text_delta', 'text': 'ISOLATION_PROBE_ONLY_NO_PROVIDER_CALL'}})
            yield encode('content_block_stop', {'index': 0})
        yield encode('message_delta', {'delta': {'stop_reason': 'tool_use' if plan else 'end_turn', 'stop_sequence': None},
            'usage': {'output_tokens': 0}})
        yield encode('message_stop', {})
    return StreamingResponse(stream(), media_type='text/event-stream')


@app.post('/v1/chat/completions')
@app.post('/v1/messages')
@app.post('/anthropic/v1/messages')
@app.post('/v1/anthropic/v1/messages')
async def completions(request: Request):
    global probe_round
    body = await request.json()
    messages = request.url.path.endswith('/messages')
    request_id = 'native-' + uuid.uuid4().hex
    append('requests.jsonl', {'at': time.time(), 'request_id': request_id, 'path': request.url.path, 'body': body})
    if args.probe:
        plan_path = out/'probe-plan.json'
        if plan_path.exists():
            plan = json.loads(plan_path.read_text()) if probe_round == 0 else []
            probe_round += 1
            return probe_response(plan)
        return JSONResponse({'error': {'type': 'permission_error', 'message': 'ISOLATION_PROBE_ONLY_NO_PROVIDER_CALL'}}, status_code=403)
    maximum = body.get('max_tokens', body.get('max_completion_tokens'))
    effort = body.get('output_config', {}).get('effort') if messages else body.get('reasoning_effort')
    if body.get('model') != 'deepseek-flash' or maximum != 8192 or effort != 'low':
        append('rejections.jsonl', {'request_id': request_id, 'reason': 'model_settings_mismatch', 'max_tokens': maximum, 'effort': effort})
        return JSONResponse({'error': {'message': 'Model settings mismatch'}}, status_code=403)
    try:
        billing.reserve(request_id, args.run_id)
    except Exception as exc:
        append('rejections.jsonl', {'request_id': request_id, 'reason': type(exc).__name__})
        return JSONResponse({'error': {'message': 'Native budget window denied request'}}, status_code=402)
    started = time.monotonic()
    endpoint = 'http://localhost' + ('/anthropic/v1/messages' if messages else '/v1/chat/completions')
    try:
        upstream = await request.app.state.client.send(request.app.state.client.build_request('POST', endpoint, json=body), stream=True)
        if upstream.status_code != 200:
            billing.settle(request_id, None)
            append('responses.jsonl', {'request_id': request_id, 'status': upstream.status_code, 'complete': False})
            await upstream.aclose()
            return JSONResponse({'error': {'message': 'Provider request failed'}}, status_code=502)
    except Exception as exc:
        billing.settle(request_id, None)
        append('responses.jsonl', {'request_id': request_id, 'error': type(exc).__name__, 'complete': False})
        return JSONResponse({'error': {'message': 'Provider unavailable'}}, status_code=503)
    if not body.get('stream'):
        usage = None
        try:
            result = json.loads(await upstream.aread())
            usage = normalize_usage(result.get('usage'), messages)
            append('responses.jsonl', {'request_id': request_id, 'complete': True, 'usage': usage,
                'duration_ms': round((time.monotonic()-started)*1000), 'response': result})
            return JSONResponse(result)
        finally:
            billing.settle(request_id, usage)
            await upstream.aclose()

    async def relay():
        usage_raw = {}
        usage = None
        complete = False
        try:
            async for line in upstream.aiter_lines():
                append('provider-stream.jsonl', {'request_id': request_id, 'line': line})
                if line == 'data: [DONE]':
                    complete = True
                elif line.startswith('data: '):
                    event = json.loads(line[6:])
                    if messages:
                        if event.get('type') == 'message_start':
                            usage_raw.update(event.get('message', {}).get('usage', {}))
                        if event.get('type') == 'message_delta':
                            usage_raw.update(event.get('usage', {}))
                        if event.get('type') == 'message_stop':
                            complete = True
                        usage = normalize_usage(usage_raw, True)
                    elif event.get('usage'):
                        usage = event['usage']
                yield (line+'\n').encode()
        finally:
            billing.settle(request_id, usage if complete else None)
            append('responses.jsonl', {'request_id': request_id, 'complete': complete, 'usage': usage,
                'duration_ms': round((time.monotonic()-started)*1000)})
            await upstream.aclose()
    return StreamingResponse(relay(), media_type='text/event-stream')


if __name__ == '__main__':
    socket = (out/'transport').resolve()/'gateway.sock'  # short path: see NATIVE_SOCKET_ROOT in run_case.py
    assert not socket.exists()
    os.umask(0o077)
    uvicorn.run(app, uds=str(socket), log_level='warning', access_log=False)
