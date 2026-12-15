"""Answer the 150 questions with both arms, sequentially, three passes.

  python3 runner/answering/run_answers.py                       # passes 1 to 3, both arms
  python3 runner/answering/run_answers.py --passes 1 --limit 3  # a small trial
  python3 runner/answering/run_answers.py --resume              # continue after a stop; finished answers are kept

Per pass the questions run in file order. For each question both arms answer before the next question starts; the arm that goes
first alternates by question (even positions Cortrix first, odd positions native first), so run-time effects fall on both arms
alike. Concurrency is 1 and a failed question is never retried. Packets are written to
$NISTA_RUN_DIR/answers/<arm>/pass<k>/<question id>/answer.json.

The runner stops and writes answers/stop-report.json when (a) the spend ledger reaches the stop threshold (PM_BUDGET_STOP_FRACTION
of PM_BUDGET_CAP_CNY, default 80 percent of 100 CNY), (b) a charge cannot be settled, (c) a provider failure, a rejected request or
a refusal is observed, or (d) the process is interrupted. It never raises the cap itself. After a stop, decide whether to continue,
and run again with --resume.

Prerequisites: docs/reproduction.md, steps 1 to 6 (data, Cortrix server, application, model proxy, native arm).
"""
from __future__ import annotations

import argparse
import asyncio
import json
import signal
import sys
import time
from decimal import Decimal
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))
import common  # noqa: E402

PROXY_RESERVATION_MICROS = 3_000_000   # the proxy reserves up to about 2.03 CNY per in-flight request


class Stop(Exception):
    pass


def stop_threshold_micros() -> int:
    common.use_application()
    from pm_mvp.budget import LIMIT_MICROS, STOP_MICROS
    return min(STOP_MICROS, LIMIT_MICROS - PROXY_RESERVATION_MICROS)


def check_spend() -> int:
    rows = common.ledger_rows()
    total = common.ledger_total(rows)
    if any(r['status'] in ('unresolved_reserved',) for r in rows):
        raise Stop('A charge could not be settled; the ledger is no longer an upper bound without review')
    if total >= stop_threshold_micros():
        raise Stop(f'Spend {Decimal(total) / 1_000_000} CNY reached the stop threshold {Decimal(stop_threshold_micros()) / 1_000_000} CNY')
    return total


def packet_path(arm: str, pass_no: int, question_id: str) -> Path:
    return common.run_dir() / 'answers' / arm / f'pass{pass_no}' / question_id / 'answer.json'


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--passes', type=int, nargs='+', choices=common.PASSES, default=list(common.PASSES))
    parser.add_argument('--arms', nargs='+', choices=common.ARMS, default=list(common.ARMS))
    parser.add_argument('--limit', type=int, help='only the first N questions of the file (a trial; not a benchmark run)')
    parser.add_argument('--questions', nargs='+', help='only these question ids')
    parser.add_argument('--resume', action='store_true', help='keep finished answers and continue')
    args = parser.parse_args(argv)

    questions = common.load_questions()
    if args.questions:
        questions = [q for q in questions if q['question_id'] in set(args.questions)]
    if args.limit:
        questions = questions[:args.limit]
    run = common.run_dir()
    if not (run / 'manifest.json').exists():
        raise SystemExit('Write the run manifest first: python3 runner/manifest.py write')
    progress_path = run / 'answers' / 'progress.json'
    if progress_path.exists() and not args.resume:
        raise SystemExit(f'{progress_path} exists; pass --resume to continue the previous run of this directory')
    progress = common.read_json(progress_path) if progress_path.exists() else {'finished': []}

    def interrupted(signum, frame):
        raise Stop(f'Interrupted by signal {signum}')
    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(sig, interrupted)

    native_used = 'native' in args.arms
    if native_used:
        import native_arm
    if 'cortrix' in args.arms:
        import app_arm
    from render_answer import answer_text  # noqa: F401  (import check)

    stop_reason = None
    try:
        for pass_no in args.passes:
            if native_used:
                native_arm.set_window(True, f'pass-{pass_no}')
            try:
                for position, question in enumerate(questions):
                    order = ['cortrix', 'native'] if position % 2 == 0 else ['native', 'cortrix']
                    for arm in [a for a in order if a in args.arms]:
                        path = packet_path(arm, pass_no, question['question_id'])
                        if path.exists():
                            continue
                        total = check_spend()
                        if arm == 'cortrix':
                            packet = asyncio.run(app_arm.run_question(question, path.parent))
                        else:
                            packet = native_arm.run_question(question, f"{question['question_id']}-p{pass_no}")
                        packet.update(pass_no=pass_no, finished_at=time.time())
                        common.write_json(path, packet)
                        row = {k: packet[k] for k in ('arm', 'pass_no', 'question_id', 'run_id', 'duration_ms', 'exit_code', 'model_requests', 'cost_upper_micros', 'immediate', 'deferred')}
                        progress['finished'].append(row)
                        progress['ledger_upper_micros'] = common.ledger_total(common.ledger_rows())
                        common.write_json(progress_path, progress)
                        print(json.dumps({'finished': len(progress['finished']), **row, 'ledger_upper_micros': progress['ledger_upper_micros']}), flush=True)
                        if packet['immediate']:
                            raise Stop('Observed during the run: ' + ', '.join(packet['immediate']))
            finally:
                if native_used:
                    native_arm.set_window(False)
    except Stop as stop:
        stop_reason = str(stop)
    except Exception as error:  # report anything unexpected the same way, with the type
        stop_reason = f'{type(error).__name__}: {error}'
    progress['state'] = 'stopped' if stop_reason else 'completed'
    progress['stop_reason'] = stop_reason
    progress['ledger_upper_micros'] = common.ledger_total(common.ledger_rows())
    common.write_json(progress_path, progress)
    if stop_reason:
        common.write_json(run / 'answers' / 'stop-report.json', {'reason': stop_reason, 'finished': len(progress['finished']),
                                                                 'ledger_upper_micros': progress['ledger_upper_micros'], 'at': time.time()})
        print('STOPPED: ' + stop_reason, file=sys.stderr)
        return 2
    print(json.dumps({'state': 'completed', 'finished': len(progress['finished'])}))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
