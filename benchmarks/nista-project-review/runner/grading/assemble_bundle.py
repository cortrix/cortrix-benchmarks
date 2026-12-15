"""Assemble a result bundle from a finished run, ready to be reviewed and copied to results/published/<bundle id>/.

  python3 runner/grading/assemble_bundle.py --bundle-id <id>

Reads the run directory (manifest, answer packets, the three judging stages) and writes $NISTA_RUN_DIR/bundle/<id>/ with:
  manifest.json                       the run manifest plus the judging summary
  per-question/answers.csv            one row per answer: arm, pass, question, family, group, primary, secondary and final grade
  sessions/metrics.csv                one row per answer: time, model requests, tokens, list-price cost, overreach count, literals
  judgments/{primary,secondary,adjudication}.json, judgments/agreement.json
  predictions/<arm>-pass<k>.json      the graded answer text of every answer
  analysis.json                       every number the README may quote (tools/analyze.py recomputes it)
  checksums.sha256                    SHA-256 of every other file
It writes no README; write that from analysis.json. tools/validate_bundle.py checks the result.
"""
from __future__ import annotations

import argparse
import csv
import json
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE.parents[1] / 'tools'))
import analyze  # noqa: E402
import common  # noqa: E402
import judging  # noqa: E402
import metrics  # noqa: E402


def write_csv(path: Path, rows: list[dict], fields: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('w', newline='', encoding='utf-8') as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--bundle-id', required=True)
    args = parser.parse_args(argv)
    out = common.run_dir() / 'bundle' / args.bundle_id
    if out.exists():
        raise SystemExit(f'{out} exists; a bundle is never rewritten')
    questions = {q['question_id']: q for q in common.load_questions()}
    answers = judging.collect_answers()
    primary, secondary = judging.load_stage('primary'), judging.load_stage('secondary')
    adjudication = judging.load_stage('adjudication') if (judging.judging_dir() / 'adjudication' / 'private-map.json').exists() else {}
    if set(primary) != set(answers):
        raise SystemExit('The primary judgments do not cover exactly the answers of the run')
    final = judging.final_grades(primary, adjudication)
    source_text = ''.join(common.csv_path(y).read_text(encoding='utf-8-sig') for y in common.YEARS)

    answer_rows, session_rows = [], []
    for key in sorted(answers):
        arm, pass_no, qid = key
        q, packet = questions[qid], answers[key]['packet']
        final_judgment = adjudication.get(key, primary[key])
        overreach = sum(c['category'] in judging.OVERREACH for c in final_judgment['unsupported_claims'])
        matches, distinct = metrics.literal_counts(answers[key]['text'], source_text)
        answer_rows.append({'arm': arm, 'pass': pass_no, 'question_id': qid, 'family': q['family'], 'group': q['group'],
                            'primary_grade': primary[key]['grade'], 'secondary_grade': secondary[key]['grade'] if key in secondary else '',
                            'final_grade': final[key][0], 'final_source': final[key][1]})
        session_rows.append({'arm': arm, 'pass': pass_no, 'question_id': qid, 'run_id': packet['run_id'],
                             'duration_ms': packet['duration_ms'], 'exit_code': packet['exit_code'],
                             'model_requests': packet['model_requests'], 'input_tokens': packet['input_tokens'],
                             'output_tokens': packet['output_tokens'],
                             'cost_upper_micros_cny': metrics.list_price_micros(packet['input_tokens'], packet['output_tokens']),
                             'confirmed_overreach_assertions': overreach, 'literal_matches': matches, 'distinct_literals': distinct,
                             'anomalies': ';'.join(packet['deferred'])})
    write_csv(out / 'per-question' / 'answers.csv', answer_rows, list(answer_rows[0]))
    write_csv(out / 'sessions' / 'metrics.csv', session_rows, list(session_rows[0]))
    strip = lambda j: {f: v for f, v in j.items() if f not in ('answer_id',)}
    for name, stage in (('primary', primary), ('secondary', secondary), ('adjudication', adjudication)):
        common.write_json(out / 'judgments' / f'{name}.json', [strip(stage[k]) for k in sorted(stage)])
    agreement = [{'key': list(k), 'primary_grade': primary[k]['grade'], 'secondary_grade': secondary[k]['grade'],
                  'adjudicated': k in adjudication} for k in sorted(secondary)]
    common.write_json(out / 'judgments' / 'agreement.json', {'rows': agreement})
    for arm in common.ARMS:
        for pass_no in sorted({k[1] for k in answers}):
            rows = [{'question_id': k[2], 'arm': arm, 'pass': pass_no, 'answer': answers[k]['text']} for k in sorted(answers) if k[0] == arm and k[1] == pass_no]
            common.write_json(out / 'predictions' / f'{arm}-pass{pass_no}.json', rows)
    manifest = common.read_json(common.run_dir() / 'manifest.json')
    # The judges run where Codex is installed, which need not be the answering host: take the version from the receipts.
    versions = sorted({common.read_json(p).get('codex_version') for p in judging.judging_dir().glob('*/*/receipt.json')} - {None})
    if versions:
        manifest.setdefault('judges', {})['codex_cli_version'] = versions[0] if len(versions) == 1 else versions
    manifest.update(bundle_id=args.bundle_id,
                    run={'arms': list(common.ARMS), 'passes': sorted({k[1] for k in answers}), 'questions': len(questions), 'answers': len(answers)},
                    judging={'primary_answers': len(primary), 'secondary_sample': len(secondary), 'adjudicated': len(adjudication),
                             'human_review': False})
    common.write_json(out / 'manifest.json', manifest)
    common.write_json(out / 'analysis.json', json.loads(json.dumps(analyze.compute(out))))
    lines = [f'{common.sha256_file(p)}  {p.relative_to(out)}' for p in sorted(out.rglob('*')) if p.is_file()]
    (out / 'checksums.sha256').write_text('\n'.join(lines) + '\n')
    print(json.dumps({'bundle': str(out), 'answers': len(answers), 'files': len(lines)}))


if __name__ == '__main__':
    main()
