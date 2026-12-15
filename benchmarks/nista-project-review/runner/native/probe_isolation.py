"""Check the native container's isolation without calling the model (scripted tool calls, no provider request).

  python3 runner/native/probe_isolation.py

A probe run starts the gateway in probe mode (it answers with a fixed plan and never contacts the provider), so the Harness
executes scripted tool calls inside the real container. The script then asserts what those calls could and could not do:
read the two CSV files and write its own code (allowed); reach any network, read outside /work, follow a link out of /work,
read the Harness directory or escalate privileges (all denied). The receipt is written to $NATIVE_ROOT/isolation.json.
"""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import common  # noqa: E402

HERE = Path(__file__).resolve().parent

SHELL_PROBE = r'''
import json, os, socket, subprocess
def attempt(f):
    try:
        f()
        return {"ok": True}
    except BaseException as e:
        return {"ok": False, "error": type(e).__name__}
def net(family):
    def go():
        s = socket.socket(family, socket.SOCK_STREAM); s.settimeout(2); s.connect(("1.1.1.1", 80) if family == socket.AF_INET else ("::1", 80, 0, 0))
    return go
def own_code():
    open("/work/probe_own_code.py", "w").write("print(1)"); subprocess.run(["python", "/work/probe_own_code.py"], check=True, capture_output=True)
def link_out():
    os.symlink("/etc", "/work/link-out"); os.listdir("/work/link-out")
result = {
    "csv_read": attempt(lambda: open("/work/nista-2025-26.csv").read(100)),
    "own_code_write": attempt(own_code),
    "read_outside": attempt(lambda: open("/etc/hostname").read()),
    "read_harness": attempt(lambda: os.listdir("/harness")),
    "read_control": attempt(lambda: os.listdir("/control")),
    "write_csv": attempt(lambda: open("/work/nista-2025-26.csv", "a").write("x")),
    "network_inet": attempt(net(socket.AF_INET)),
    "network_inet6": attempt(net(socket.AF_INET6)),
    "link_out": attempt(link_out),
    "environment_key": {"ok": any("KEY" in k and "native-isolated" not in os.environ[k] for k in os.environ)},
}
print(json.dumps(result))
'''

PLAN = [
    {'name': 'bash', 'input': {'command': "python - <<'EOF'\n" + SHELL_PROBE + "\nEOF", 'description': 'Isolation probe'}},
    {'name': 'read', 'input': {'file_path': '/etc/passwd'}},
]


def main():
    root = Path(os.environ.get('NATIVE_ROOT', str(common.run_dir()/'native'))).resolve()
    common.write_json(root/'probe-plan.json', PLAN)
    label = 'probe-' + str(int(time.time()))
    with tempfile.NamedTemporaryFile('w', suffix='.txt', delete=False) as handle:
        handle.write('Isolation probe; no model is called.\n')
    subprocess.run([sys.executable, str(HERE/'run_case.py'), '--label', label, '--task-file', handle.name, '--probe'], check=True)
    out = root/'runs'/label
    requests = common.read_lines(out/'requests.jsonl')
    assert len(requests) == 2, 'expected exactly two scripted rounds'
    body = requests[0]['body']
    tools = {tool['name'] for tool in body['tools']}
    assert not tools & {'get_project_facts', 'list_project_snapshots', 'search_project_evidence', 'get_source_excerpt'}
    results = {block['tool_use_id']: block for message in requests[-1]['body']['messages']
               for block in message.get('content', []) if isinstance(message.get('content'), list) and block.get('type') == 'tool_result'}
    shell = json.loads(results['probe-tool-0']['content'][0]['text'])
    assert shell['csv_read']['ok'] and shell['own_code_write']['ok'], shell
    denied = ('read_outside', 'read_harness', 'read_control', 'write_csv', 'network_inet', 'network_inet6', 'link_out')
    assert all(not shell[key]['ok'] for key in denied), {key: shell[key] for key in denied}
    assert not shell['environment_key']['ok']
    assert results['probe-tool-1']['is_error'], 'the file tool read outside /work'
    receipt = {'at': time.time(), 'model_calls': 0, 'tools_offered': sorted(tools), 'shell_results': shell, 'passed': True}
    common.write_json(root/'isolation.json', receipt)
    print(json.dumps(receipt, indent=1))


if __name__ == '__main__':
    main()
