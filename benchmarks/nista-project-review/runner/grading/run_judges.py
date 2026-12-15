"""Run the fresh judge sessions of one stage with the Codex CLI, then validate and collect their judgments.

  python3 runner/grading/run_judges.py primary                # every job of the stage that has no judgments yet
  python3 runner/grading/run_judges.py primary --dry-run      # print the commands only
  python3 runner/grading/run_judges.py primary --group group-03

Each job is one fresh `codex exec` session: model gpt-6.1-sol, reasoning effort high, workspace-write sandbox with network access
off, web search disabled, no user configuration or rules files loaded, working directory = the job directory. Environment:
  JUDGE_MODEL (default gpt-6.1-sol), JUDGE_EFFORT (default high), CODEX_BIN (default codex), JUDGE_TIMEOUT_SECONDS (default 5400).

Each session's JSONL event stream is saved as events.jsonl in the job directory. The runner fails a job when the stream shows a
web search, an MCP tool call or a network request, when an input file changed, or when the judgments do not validate
(judging.validate_judgments). A failed job is kept for inspection and is not retried automatically; delete its judgments.* and
receipt.json files to run it again. Judges receive no information beyond the job directory. The sessions use your Codex account.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))
import judging  # noqa: E402
import common  # noqa: E402

FORBIDDEN_EVENT_MARKERS = ('web_search', 'mcp_tool_call', 'mcp_call', '"type": "network')


def command_for(job: Path, adjudication: bool) -> list[str]:
    return [os.environ.get('CODEX_BIN', 'codex'), 'exec',
            '--ignore-user-config', '--ignore-rules', '--skip-git-repo-check', '--json',
            '-m', os.environ.get('JUDGE_MODEL', 'gpt-6.1-sol'),
            '-c', f'model_reasoning_effort="{os.environ.get("JUDGE_EFFORT", "high")}"',
            '-c', 'web_search="disabled"',
            '-s', 'workspace-write', '-c', 'sandbox_workspace_write.network_access=false',
            '-C', str(job), '-o', str(job / 'last-message.txt'), '-']


def stream_violations(events_path: Path) -> list[str]:
    if not events_path.exists():
        return ['no event stream']
    text = events_path.read_text(encoding='utf-8', errors='replace')
    return [marker for marker in FORBIDDEN_EVENT_MARKERS if marker in text]


def run_job(job: Path, adjudication: bool, dry_run: bool) -> str:
    command = command_for(job, adjudication)
    prompt = (job / 'task.md').read_text(encoding='utf-8')
    if dry_run:
        print(' '.join(command), '< task.md')
        return 'dry-run'
    started = time.time()
    with (job / 'events.jsonl').open('w') as events:
        result = subprocess.run(command, input=prompt, text=True, stdout=events, stderr=subprocess.PIPE,
                                timeout=int(os.environ.get('JUDGE_TIMEOUT_SECONDS', '5400')))
    problems = []
    if result.returncode:
        problems.append(f'codex exited with {result.returncode}: {result.stderr[-300:]}')
    problems += ['forbidden event in stream: ' + m for m in stream_violations(job / 'events.jsonl')]
    data = common.read_json(job / 'judgments.json') if (job / 'judgments.json').exists() else {}
    if data.get('status') != 'complete':
        problems.append('judgments.json is missing or not complete')
    else:
        problems += judging.validate_judgments(job, data['judgments'], adjudication)
    version = subprocess.run([command[0], '--version'], capture_output=True, text=True).stdout.strip()
    common.write_json(job / 'receipt.json', {'command': command, 'codex_version': version, 'seconds': round(time.time() - started),
                                             'problems': problems, 'passed': not problems})
    return 'failed: ' + '; '.join(problems[:3]) if problems else 'ok'


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('stage', choices=['primary', 'secondary', 'adjudication'])
    parser.add_argument('--group')
    parser.add_argument('--dry-run', action='store_true')
    args = parser.parse_args(argv)
    root = judging.judging_dir() / args.stage
    groups = sorted(common.read_json(root / 'private-map.json')['groups'])
    failed = 0
    for group in groups:
        if args.group and group != args.group:
            continue
        job = root / group
        if (job / 'receipt.json').exists():
            continue
        status = run_job(job, args.stage == 'adjudication', args.dry_run)
        print(f'{args.stage}/{group}: {status}', flush=True)
        failed += status.startswith('failed')
    return 1 if failed else 0


if __name__ == '__main__':
    raise SystemExit(main())
