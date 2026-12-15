"""One run directory, one native Harness session, one isolated tool workspace.

  python3 runner/native/run_case.py --label Q001-p1 --task-file <file>

The native root (NATIVE_ROOT, default $NISTA_RUN_DIR/native) must have been prepared with prepare_native.py and the provider
relay must be running (provider_relay.py). The container has no network; its only way out is the per-run gateway socket.
Environment: NATIVE_IMAGE (default python:3.14-slim), DSH_RUNTIME_DIR (directory of the Harness linux-x64 runtime binary),
NATIVE_TIMEOUT_SECONDS (default 720).
"""
import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import common  # noqa: E402


def runtime_dir():
    if os.environ.get('DSH_RUNTIME_DIR'):
        return Path(os.environ['DSH_RUNTIME_DIR']).resolve()
    spec = importlib.util.find_spec('deepseek_harness_runtime')
    if spec is None or not spec.submodule_search_locations:
        raise SystemExit('Set DSH_RUNTIME_DIR or install the Harness package (app/requirements.lock.txt)')
    return Path(list(spec.submodule_search_locations)[0]) / 'runtime'


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--label', required=True)
    parser.add_argument('--task-file', required=True)
    parser.add_argument('--probe', action='store_true', help='isolation probe: scripted tool calls, no provider call')
    args = parser.parse_args()
    root = Path(os.environ.get('NATIVE_ROOT', str(common.run_dir()/'native'))).resolve()
    runtime = runtime_dir()
    image = os.environ.get('NATIVE_IMAGE', 'python:3.14-slim')
    timeout = int(os.environ.get('NATIVE_TIMEOUT_SECONDS', '720'))
    out = root/'runs'/args.label
    out.mkdir(parents=True)
    for name in ('work', 'harness'):
        (out/name).mkdir()
    # A Unix socket path is limited to about 108 bytes, so the gateway socket lives in a short directory
    # (NATIVE_SOCKET_ROOT, default /tmp/nista-native); out/transport is a link to it for the record.
    socket_root = Path(os.environ.get('NATIVE_SOCKET_ROOT', '/tmp/nista-native'))
    socket_root.mkdir(mode=0o700, parents=True, exist_ok=True)
    transport = Path(tempfile.mkdtemp(prefix='t-', dir=socket_root))
    (out/'transport').symlink_to(transport, target_is_directory=True)
    run_id = 'native-' + uuid.uuid4().hex
    task = Path(args.task_file).read_text()
    window_path = root/'window.json'
    if args.probe:
        if (root/'probe-plan.json').exists():
            (out/'probe-plan.json').write_text((root/'probe-plan.json').read_text())
    else:
        window = json.loads(window_path.read_text())
        assert window['paid_calls_allowed'] and not window['allowed_runs'], 'The native window must be open and idle'
        window['allowed_runs'] = [run_id]
        common.write_json(window_path, window)
    gateway_log = (out/'gateway.log').open('w')
    gateway = subprocess.Popen([sys.executable, str(Path(__file__).with_name('gateway.py')),
        '--run-dir', str(out), '--run-id', run_id, *(['--probe'] if args.probe else [])],
        stdout=gateway_log, stderr=subprocess.STDOUT, start_new_session=True)
    for _ in range(100):
        if (out/'transport/gateway.sock').exists():
            break
        if gateway.poll() is not None:
            raise RuntimeError('The gateway exited before its socket was ready; see ' + str(out/'gateway.log'))
        time.sleep(.1)
    else:
        raise RuntimeError('The gateway socket was not ready in time')
    name = 'pm-native-' + args.label.lower().replace('_', '-')
    command = ['docker', 'run', '--rm', '-i', '--name', name, '--network', 'none', '--cap-drop', 'ALL',
        '--security-opt', 'no-new-privileges', '--read-only', '--user', f'{os.getuid()}:{os.getgid()}',
        '--pids-limit', '256', '--memory', '2g', '--cpus', '2', '--tmpfs', '/tmp:rw,nosuid,nodev,exec,size=268435456',
        '-v', f'{runtime}:/runtime:ro',
        '-v', f'{out}/work:/work:rw', '-v', f'{out}/harness:/harness:rw',
        '-v', f'{transport}:/transport:ro', '-w', '/work']
    for filename in ('native.patch.yml', 'path-policy.mjs', 'sandbox-exec', 'container_run.py'):
        command += ['-v', f'{root}/control/{filename}:/control/{filename}:ro']
    csv_hashes = {}
    for year in common.YEARS:
        filename = f'nista-{year}.csv'
        path = root/'csv'/filename
        csv_hashes[filename] = hashlib.sha256(path.read_bytes()).hexdigest()
        command += ['-v', f'{path}:/work/{filename}:ro']
    command += [image, 'python', '/control/container_run.py']
    (out/'launch.json').write_text(json.dumps({'run_id': run_id, 'label': args.label, 'probe_only': args.probe,
        'command': command, 'task': task, 'csv_sha256': csv_hashes, 'started_at': time.time()}, indent=2) + '\n')
    started = time.monotonic()
    try:
        result = subprocess.run(command, input=task, text=True, capture_output=True, timeout=timeout)
        (out/'stdout.json').write_text(result.stdout)
        (out/'stderr.txt').write_text(result.stderr)
        receipt = {'run_id': run_id, 'label': args.label, 'exit_code': result.returncode,
            'duration_ms': round((time.monotonic()-started)*1000), 'probe_only': args.probe}
        (out/'run.json').write_text(json.dumps(receipt, indent=2) + '\n')
        print(json.dumps(receipt), flush=True)
    finally:
        if not args.probe:
            window = json.loads(window_path.read_text())
            window['allowed_runs'] = []
            common.write_json(window_path, window)
        # Let the gateway finish accounting for the last response before it ends.
        time.sleep(1)
        gateway.terminate()
        gateway.wait(timeout=10)
        gateway_log.close()


if __name__ == '__main__':
    main()
