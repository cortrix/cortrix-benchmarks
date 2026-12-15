"""Prepare the native arm: control files, the compiled sandbox helper, the CSV files and the container image.

  python3 runner/native/prepare_native.py            # creates $NATIVE_ROOT (default $NISTA_RUN_DIR/native)

Needs Docker on a Linux x86-64 host (the Harness runtime binary used in the container is linux-x64), the two verified CSV
files in $NISTA_DATA_DIR, and the Harness package installed (app/requirements.lock.txt). It makes no model call.
"""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import common  # noqa: E402

HERE = Path(__file__).resolve().parent


def main():
    root = Path(os.environ.get('NATIVE_ROOT', str(common.run_dir()/'native'))).resolve()
    image = os.environ.get('NATIVE_IMAGE', 'python:3.14-slim')
    for sub in ('control', 'csv', 'runs', 'private'):
        (root/sub).mkdir(parents=True, exist_ok=True)
    for year in common.YEARS:
        source = common.csv_path(year)
        if not source.exists():
            raise SystemExit(f'Missing {source}; run runner/data/fetch_nista.py first')
        shutil.copyfile(source, root/'csv'/source.name)
    for name in ('native.patch.yml', 'path-policy.mjs', 'container_run.py'):
        shutil.copyfile(HERE/name, root/'control'/name)
    subprocess.run(['docker', 'pull', image], check=True)
    digest = subprocess.run(['docker', 'image', 'inspect', image, '--format', '{{.Id}}'], check=True, capture_output=True, text=True).stdout.strip()
    # Compile the confinement helper (Landlock and seccomp) for the same Linux the container runs.
    subprocess.run(['docker', 'run', '--rm', '-v', f'{HERE}:/src:ro', '-v', f'{root}/control:/out', 'gcc:13',
                    'gcc', '-O2', '-static', '-o', '/out/sandbox-exec', '/src/sandbox_exec.c'], check=True)
    if not (root/'window.json').exists():
        common.write_json(root/'window.json', {'paid_calls_allowed': False, 'allowed_runs': []})
    identity = {'image': image, 'image_id': digest,
                'control_sha256': {p.name: common.sha256_file(p) for p in sorted((root/'control').iterdir())},
                'csv_sha256': {p.name: common.sha256_file(p) for p in sorted((root/'csv').iterdir())}}
    common.write_json(root/'identity.json', identity)
    print(json.dumps(identity, indent=1))


if __name__ == '__main__':
    main()
