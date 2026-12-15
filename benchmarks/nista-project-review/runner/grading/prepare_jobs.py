"""Build the anonymous judge jobs of one stage.

  python3 runner/grading/prepare_jobs.py primary         # all answers, groups of at most 40
  python3 runner/grading/prepare_jobs.py secondary       # a seeded 20 percent sample, re-anonymized, groups of at most 40
  python3 runner/grading/prepare_jobs.py adjudication    # answers on which primary and secondary differ materially

A job directory holds the rules, the questions and criteria of its answers, the anonymized answers and the two CSV files; it
never holds the arm, the pass or the reference answers. The private map (answer id to arm, pass and question) is written next to
the jobs and is only read when the judgments are collected. Run the stages in order; each needs the previous one graded
(runner/grading/run_judges.py).
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))
import judging  # noqa: E402
import common  # noqa: E402


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('stage', choices=['primary', 'secondary', 'adjudication'])
    args = parser.parse_args(argv)
    stage = args.stage
    root = judging.judging_dir() / stage
    if (root / 'private-map.json').exists():
        raise SystemExit(f'{root} already holds jobs; jobs are never rebuilt')
    questions = {q['question_id']: q for q in common.load_questions()}
    criteria = common.read_json(common.BENCH_DIR / 'references' / 'judge-criteria.json')
    answers = judging.collect_answers()
    template_name = 'judge-adjudication.md' if stage == 'adjudication' else 'judge-primary.md'
    template = (common.BENCH_DIR / 'prompts' / template_name).read_text(encoding='utf-8')
    groups: dict[str, dict] = {}
    if stage == 'primary':
        for number, keys in enumerate(judging.split_groups(sorted(answers), 'primary'), 1):
            name = f'group-{number:02d}'
            groups[name] = judging.build_job(root / name, stage, name, [(k, answers[k]['text']) for k in keys], questions, criteria, template)
    elif stage == 'secondary':
        sample = judging.secondary_sample(sorted(answers))
        for number, keys in enumerate(judging.split_groups(sample, 'secondary'), 1):
            name = f'group-{number:02d}'
            groups[name] = judging.build_job(root / name, stage, name, [(k, answers[k]['text']) for k in keys], questions, criteria, template)
    else:
        primary, secondary = judging.load_stage('primary'), judging.load_stage('secondary')
        disputes = sorted(k for k in secondary if judging.material_difference(primary[k], secondary[k]))
        common.write_json(judging.judging_dir() / 'comparison.json',
                          {'sampled': len(secondary), 'disputes': [list(k) for k in disputes],
                           'grade_matches': sum(primary[k]['grade'] == secondary[k]['grade'] for k in secondary)})
        if not disputes:
            print('No material disagreement; no adjudication needed.')
            common.write_json(root / 'private-map.json', {'groups': {}, 'orders': {}})
            return
        opinions, orders, items = {}, {}, []
        for number, key in enumerate(disputes, 1):
            anon = f'B{number:04d}'
            strip = lambda j: {f: v for f, v in j.items() if f not in ('answer_id', 'arm', 'pass')}
            pair, sources = judging.shuffled_pair(key, strip(primary[key]), strip(secondary[key]))
            opinions[anon] = pair
            orders[anon] = sources
            items.append((key, answers[key]['text']))
        for number in range(0, len(items), judging.GROUP_SIZE):
            chunk = items[number:number + judging.GROUP_SIZE]
            name = f'group-{number // judging.GROUP_SIZE + 1:02d}'
            # Answer ids are numbered per job, so remap opinions of this chunk to the job's own ids.
            chunk_opinions, chunk_orders = {}, {}
            for local, (key, _) in enumerate(chunk, 1):
                global_anon = f'B{number + local:04d}'
                chunk_opinions[f'B{local:04d}'] = opinions[global_anon]
                chunk_orders[f'B{local:04d}'] = orders[global_anon]
            groups[name] = judging.build_job(root / name, stage, name, chunk, questions, criteria, template, opinions=chunk_opinions)
            for anon in groups[name]:
                groups[name][anon]['opinion_source_by_label'] = chunk_orders[anon]
    common.write_json(root / 'private-map.json', {'groups': groups, 'seed_sha256': judging.seed_text()})
    print(json.dumps({'stage': stage, 'jobs': len(groups), 'answers': sum(len(g) for g in groups.values())}))


if __name__ == '__main__':
    main()
