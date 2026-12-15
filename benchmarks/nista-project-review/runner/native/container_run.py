"""Launch the unmodified Harness headless CLI with its native tools in one isolated container."""
import asyncio
import json
import os
from pathlib import Path
import sys
import threading
import time
import subprocess


async def connection(reader, writer):
    remote_reader, remote_writer = await asyncio.open_unix_connection('/transport/gateway.sock')
    async def copy(source, destination):
        try:
            while data := await source.read(65536):
                destination.write(data)
                await destination.drain()
        finally:
            destination.close()
    await asyncio.gather(copy(reader, remote_writer), copy(remote_reader, writer), return_exceptions=True)


def transport(ready):
    async def main():
        server = await asyncio.start_server(connection, '127.0.0.1', 18847)
        ready.set()
        async with server:
            await server.serve_forever()
    asyncio.run(main())


ready = threading.Event()
threading.Thread(target=transport, args=(ready,), daemon=True).start()
assert ready.wait(10)
task = sys.stdin.read()
assert task.strip()
environment = {'PATH': '/usr/local/bin:/usr/bin:/bin', 'HOME': '/work', 'LANG': 'C.UTF-8',
    'DSH_HOME': '/harness', 'DEEPSEEK_API_KEY': 'native-isolated-no-provider-credential',
    'DEEPSEEK_BASE_URL': 'http://127.0.0.1:18847/v1', 'DSH_TELEMETRY_MODE': 'OFF'}
started = time.monotonic()
result = subprocess.run(['/runtime/deepseek-harness-sdk-runtime-linux-x64', '--profile', 'headless',
    '--patch', '/control/native.patch.yml', '--json', '-'], input=task, text=True,
    cwd='/work', env=environment, capture_output=True, timeout=660)
Path('/harness/native-events.jsonl').write_text(result.stdout)
Path('/harness/native-stderr.txt').write_text(result.stderr)
print(json.dumps({'duration_ms': round((time.monotonic()-started)*1000), 'exit_code': result.returncode,
    'stdout': result.stdout, 'stderr': result.stderr}, ensure_ascii=False), flush=True)
raise SystemExit(result.returncode)
