"""Record the identities of everything a run depends on, so a result can be traced to exact software.

  python3 runner/manifest.py write            # writes $NISTA_RUN_DIR/manifest.json before the first answer
  python3 runner/manifest.py check            # fails when a recorded identity no longer matches the machine

Recorded: the Cortrix commit (from CORTRIX_REPO_DIR) and the image id of the running Cortrix container image (CORTRIX_IMAGE,
default cortrix-pm-review:local, the tag app/deploy/start-core.sh builds), the application build hash, the Harness package versions and runtime binary hash, the native
container image id, the model and its settings, the question, rubric and reference file hashes, the dataset hashes and the spend
settings. It records no host name and no local path. It makes no model call.
"""
from __future__ import annotations

import argparse
import importlib.metadata
import importlib.util
import json
import os
import platform
import subprocess
import sys
from pathlib import Path

import common

sys.path.insert(0, str(common.BENCH_DIR / 'tools'))
sys.path.insert(0, str(common.BENCH_DIR / 'runner' / 'data'))
import app_build_sha  # noqa: E402
import fetch_nista  # noqa: E402

MODEL = {'provider': 'DeepSeek', 'model': 'deepseek-flash', 'reasoning_effort': 'low', 'max_output_tokens': 8192,
         'concurrency': 1, 'automatic_retries': 0}
JUDGE = {'model': 'gpt-6.1-sol', 'reasoning_effort': 'high', 'client': 'Codex CLI', 'network': 'disabled', 'web': 'disabled',
         'primary_group_size': 40, 'secondary_sample_fraction': 0.2, 'adjudicator': 'third fresh session', 'human_review': False}


def command(*args, cwd=None) -> str | None:
    try:
        return subprocess.run(args, cwd=cwd, capture_output=True, text=True, check=True, timeout=60).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None


def collect() -> dict:
    repo = os.environ.get('CORTRIX_REPO_DIR')
    runtime_spec = importlib.util.find_spec('deepseek_harness_runtime')
    runtime_binary = None
    if runtime_spec and runtime_spec.submodule_search_locations:
        candidate = Path(list(runtime_spec.submodule_search_locations)[0]) / 'runtime' / 'deepseek-harness-sdk-runtime-linux-x64'
        runtime_binary = common.sha256_file(candidate) if candidate.exists() else None

    def version(name):
        try:
            return importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            return None

    native_identity = Path(os.environ.get('NATIVE_ROOT', str(common.run_dir() / 'native'))) / 'identity.json'
    return {
        'schema': 'nista-run-manifest-1',
        'cortrix': {
            'commit': command('git', '-C', repo, 'rev-parse', 'HEAD') if repo else None,
            'image': os.environ.get('CORTRIX_IMAGE', 'cortrix-pm-review:local'),
            'image_id': command('docker', 'image', 'inspect', os.environ.get('CORTRIX_IMAGE', 'cortrix-pm-review:local'), '--format', '{{.Id}}'),
            'running_container_image_id': command('docker', 'inspect', os.environ.get('CORTRIX_COMPOSE_PROJECT', 'pm-review-core') + '-cortrix-1', '--format', '{{.Image}}'),
        },
        'application': {'build_sha': app_build_sha.build_sha(common.APP_DIR)},
        'harness': {'sdk': version('deepseek-harness-sdk'), 'runtime_bin': version('deepseek-harness-runtime-bin'),
                    'runtime_binary_sha256': runtime_binary},
        'native_container': common.read_json(native_identity) if native_identity.exists() else None,
        'model': MODEL,
        'judges': {**JUDGE, 'codex_cli_version': command('codex', '--version')},
        'dataset': {name: {k: spec[k] for k in ('url', 'bytes', 'sha256', 'data_rows', 'columns')} for name, spec in fetch_nista.FILES.items()},
        'question_set': {'questions_sha256': common.sha256_file(common.BENCH_DIR / 'questions/questions.json'),
                         'references_sha256': common.sha256_file(common.BENCH_DIR / 'references/reference-answers.json'),
                         'judge_criteria_sha256': common.sha256_file(common.BENCH_DIR / 'references/judge-criteria.json'),
                         'rubric_sha256': common.sha256_file(common.BENCH_DIR / 'rubric/rules.md'),
                         'prompts_sha256': {p.name: common.sha256_file(p) for p in sorted((common.BENCH_DIR / 'prompts').glob('*.md'))}},
        'spend': {'cap_cny': os.environ.get('PM_BUDGET_CAP_CNY', '100'), 'stop_fraction': os.environ.get('PM_BUDGET_STOP_FRACTION', '0.8'),
                  'list_price_cny_per_million_tokens': {'input': 2, 'output': 8}},
        'environment': {'python': platform.python_version(), 'system': platform.system(), 'machine': platform.machine()},
    }


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('action', choices=['write', 'check'])
    parser.add_argument('--allow-missing', action='store_true', help='write the manifest even when an identity cannot be read (not for a measured run)')
    args = parser.parse_args(argv)
    target = common.run_dir() / 'manifest.json'
    current = collect()
    if args.action == 'write':
        required = {'cortrix commit': current['cortrix']['commit'], 'cortrix image id': current['cortrix']['image_id'],
                    'harness sdk version': current['harness']['sdk'], 'harness runtime binary': current['harness']['runtime_binary_sha256'],
                    'native container identity': current['native_container']}
        missing = [name for name, value in required.items() if not value]
        if missing and not args.allow_missing:
            raise SystemExit('Cannot read: ' + ', '.join(missing) + '. Set CORTRIX_REPO_DIR, start the Cortrix image, install the Harness packages and run runner/native/prepare_native.py.')
        if target.exists():
            raise SystemExit(f'{target} already exists; a run records its identities once')
        common.write_json(target, current)
        print(json.dumps(current, indent=1))
        return
    recorded = common.read_json(target)
    differences = [key for key in ('cortrix', 'application', 'harness', 'model', 'question_set', 'dataset') if recorded.get(key) != current.get(key)]
    if differences:
        raise SystemExit('The machine differs from the recorded manifest in: ' + ', '.join(differences))
    print('ok: the machine matches the recorded identities')


if __name__ == '__main__':
    main()
