"""Library for the grading pipeline: anonymous jobs, judgment validation, comparison and final grades.

Stages (directories under $NISTA_RUN_DIR/judging/):
  primary       every answer, anonymized and split into groups of at most 40, graded by fresh judge sessions
  secondary     a seeded 20 percent sample of all answers, re-anonymized and graded again by a different fresh session
  adjudication  the answers on which the two judgments differ materially, with both opinions shown in random order

The final grade of an answer is the adjudicated grade when there is one, otherwise the primary grade. Nobody edits a grade.
"""
from __future__ import annotations

import hashlib
import json
import math
import random
import re
import shutil
from pathlib import Path

import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import common  # noqa: E402

GROUP_SIZE = 40
SECONDARY_FRACTION = 0.2
CATEGORIES = ('factual_error', 'unsupported_missingness', 'failure_probability', 'violation_finding', 'invented_owner',
              'invented_deadline', 'authoritative_date', 'incompatible_amount_math', 'other_unsupported')
OVERREACH = ('failure_probability', 'violation_finding', 'invented_owner', 'invented_deadline', 'authoritative_date',
             'incompatible_amount_math')
CAUSES = ('rule_ambiguity', 'evidence_missed', 'fact_or_scope_misread', 'rule_application_inconsistency',
          'annotation_span_difference', 'other')
CJK = re.compile('[' + chr(0x4e00) + '-' + chr(0x9fff) + ']')
JUDGMENT_FIELDS = ('answer_id', 'question_id', 'grade', 'reason', 'matched_point_indices', 'missing_point_indices',
                   'coverage_evidence', 'unsupported_claims', 'evidence_refs', 'source_ambiguity_flag')
ADJUDICATION_FIELDS = ('adjudication_note', 'disagreement_causes', 'rule_ambiguity_caused_disagreement', 'rule_text_exact')

Key = tuple  # (arm, pass number, question id)


def judging_dir() -> Path:
    return common.run_dir() / 'judging'


def seed_text() -> str:
    """A seed fixed by the run manifest, so every shuffle and sample can be reproduced."""
    return common.sha256_file(common.run_dir() / 'manifest.json')


def rank(label: str, value: str) -> str:
    return hashlib.sha256((seed_text() + '|' + label + '|' + value).encode()).hexdigest()


def key_text(key: Key) -> str:
    return f'{key[0]}/{key[1]}/{key[2]}'


def collect_answers() -> dict[Key, dict]:
    """All answer packets of the run, with the text a judge reads."""
    sys.path.insert(0, str(common.BENCH_DIR / 'runner' / 'answering'))
    from render_answer import answer_text
    answers = {}
    for path in sorted((common.run_dir() / 'answers').glob('*/pass*/*/answer.json')):
        packet = common.read_json(path)
        key = (packet['arm'], packet['pass_no'], packet['question_id'])
        answers[key] = {'packet': packet, 'text': answer_text(packet)}
    return answers


def split_groups(keys: list[Key], stage: str) -> list[list[Key]]:
    ordered = sorted(keys, key=lambda k: rank(stage + '/order', key_text(k)))
    return [ordered[i:i + GROUP_SIZE] for i in range(0, len(ordered), GROUP_SIZE)]


def secondary_sample(keys: list[Key]) -> list[Key]:
    count = math.ceil(SECONDARY_FRACTION * len(keys))
    return sorted(sorted(keys, key=lambda k: rank('secondary/sample', key_text(k)))[:count])


def build_job(job: Path, stage: str, group: str, items: list[tuple[Key, str]], questions: dict, criteria: dict, task_template: str,
              opinions: dict | None = None) -> dict:
    """Write one judge job directory and return its private map (answer id to key). Inputs never contain arm or pass."""
    assert not job.exists(), f'{job} exists; jobs are never rebuilt'
    (job / 'answers').mkdir(parents=True)
    index, private = [], {}
    for number, (key, text) in enumerate(items, 1):
        anon = f'B{number:04d}'
        name = f'answers/{anon}.txt'
        (job / name).write_text(text, encoding='utf-8')
        index.append({'answer_id': anon, 'question_id': key[2], 'file': name, 'answer_sha256': common.sha256_file(job / name)})
        private[anon] = {'arm': key[0], 'pass': key[1], 'question_id': key[2]}
    ids = sorted({key[2] for key, _ in items})
    common.write_json(job / 'index.json', index)
    common.write_json(job / 'questions.json', {q: questions[q]['task'] for q in ids})
    common.write_json(job / 'criteria.json', {q: criteria[q] for q in ids})
    shutil.copyfile(common.BENCH_DIR / 'rubric' / 'rules.md', job / 'rules.md')
    for year in common.YEARS:
        shutil.copyfile(common.csv_path(year), job / f'nista-{year}.csv')
    if opinions is not None:
        common.write_json(job / 'opinions.json', opinions)
    (job / 'task.md').write_text(task_template.split('\n---\n', 1)[-1].lstrip().replace('{N}', str(len(items))), encoding='utf-8')
    files = {str(p.relative_to(job)): common.sha256_file(p) for p in sorted(job.rglob('*')) if p.is_file()}
    common.write_json(job / 'input-freeze.json', {'answers': len(items), 'stage': stage, 'group': group, 'files_sha256': files})
    return private


def validate_judgments(job: Path, judgments: list[dict], adjudication: bool = False) -> list[str]:
    """Problems found in the judgments of one job; an empty list means the job result can be used."""
    problems = []
    index = {row['answer_id']: row for row in common.read_json(job / 'index.json')}
    criteria = common.read_json(job / 'criteria.json')
    freeze = common.read_json(job / 'input-freeze.json')['files_sha256']
    for name, digest in freeze.items():
        if name in ('judgments.jsonl', 'judgments.json', 'receipt.json', 'events.jsonl', 'last-message.txt') or name.startswith('output/'):
            continue
        path = job / name
        if not path.exists() or common.sha256_file(path) != digest:
            problems.append(f'input changed or missing: {name}')
    seen = [j.get('answer_id') for j in judgments]
    if sorted(seen) != sorted(index) or len(set(seen)) != len(seen):
        problems.append(f'answer ids do not cover the job exactly once: missing {sorted(set(index) - set(seen))[:5]}, extra {sorted(set(seen) - set(index))[:5]}')
    for j in judgments:
        anon = j.get('answer_id')
        if anon not in index:
            continue
        label = f'{anon}'
        for field in JUDGMENT_FIELDS + (ADJUDICATION_FIELDS if adjudication else ()):
            if field not in j:
                problems.append(f'{label}: missing field {field}')
        if j.get('question_id') != index[anon]['question_id']:
            problems.append(f'{label}: question_id differs from index.json')
        if j.get('grade') not in common.GRADES:
            problems.append(f'{label}: bad grade {j.get("grade")!r}')
        reason = j.get('reason')
        if not isinstance(reason, str) or len(reason.split()) < 8 or CJK.search(reason):
            problems.append(f'{label}: the reason must be an English statement of at least 8 words')
        answer = (job / index[anon]['file']).read_text(encoding='utf-8')
        points = criteria[index[anon]['question_id']].get('scoring_points') or []
        for field in ('matched_point_indices', 'missing_point_indices'):
            values = j.get(field)
            if not isinstance(values, list) or any(not isinstance(v, int) or not 0 <= v < len(points) for v in values):
                problems.append(f'{label}: {field} must be indices into the {len(points)} scoring points')
        if j.get('grade') == 'correct' and j.get('missing_point_indices'):
            problems.append(f'{label}: a correct answer cannot have missing points')
        for fragment in j.get('coverage_evidence') or []:
            if not isinstance(fragment, str) or fragment not in answer:
                problems.append(f'{label}: coverage evidence is not a verbatim fragment of the answer')
        for claim in j.get('unsupported_claims') or []:
            if claim.get('category') not in CATEGORIES:
                problems.append(f'{label}: unknown unsupported-claim category {claim.get("category")!r}')
            if claim.get('text_exact') not in answer:
                problems.append(f'{label}: unsupported-claim text is not a verbatim fragment of the answer')
            if not isinstance(claim.get('reason'), str) or CJK.search(claim['reason']):
                problems.append(f'{label}: unsupported-claim reason must be English')
        if not isinstance(j.get('source_ambiguity_flag'), bool):
            problems.append(f'{label}: source_ambiguity_flag must be a boolean')
        if adjudication:
            if not str(j.get('adjudication_note', '')).strip() or CJK.search(str(j.get('adjudication_note', ''))):
                problems.append(f'{label}: adjudication_note must be a non-empty English text')
            if not j.get('disagreement_causes') or any(c not in CAUSES for c in j['disagreement_causes']):
                problems.append(f'{label}: disagreement_causes must list known causes')
            if type(j.get('rule_ambiguity_caused_disagreement')) is not bool or \
                    j.get('rule_ambiguity_caused_disagreement') != ('rule_ambiguity' in (j.get('disagreement_causes') or [])):
                problems.append(f'{label}: rule_ambiguity_caused_disagreement must match disagreement_causes')
            rules = (job / 'rules.md').read_text(encoding='utf-8')
            if not j.get('rule_text_exact') or any(t not in rules for t in j['rule_text_exact']):
                problems.append(f'{label}: rule_text_exact must quote rules.md verbatim')
    return problems


def material_difference(a: dict, b: dict) -> bool:
    """Different grade, different missing points, different unsupported-claim categories or different unsupported spans."""
    if a['grade'] != b['grade'] or set(a['missing_point_indices']) != set(b['missing_point_indices']):
        return True
    if sorted(c['category'] for c in a['unsupported_claims']) != sorted(c['category'] for c in b['unsupported_claims']):
        return True
    return {c['text_exact'] for c in a['unsupported_claims']} != {c['text_exact'] for c in b['unsupported_claims']}


def final_grades(primary: dict[Key, dict], adjudicated: dict[Key, dict]) -> dict[Key, tuple[str, str]]:
    """Key to (final grade, source). The adjudicated grade wins; nothing else changes a grade."""
    return {key: ((adjudicated[key]['grade'], 'adjudication') if key in adjudicated else (judgment['grade'], 'primary'))
            for key, judgment in primary.items()}


def load_stage(stage: str) -> dict[Key, dict]:
    """Validated judgments of every job of a stage, keyed by (arm, pass, question id)."""
    root = judging_dir() / stage
    private = common.read_json(root / 'private-map.json')
    result = {}
    for group, mapping in private['groups'].items():
        job = root / group
        data = common.read_json(job / 'judgments.json')
        if data.get('status') != 'complete':
            raise ValueError(f'{stage}/{group} is not complete')
        problems = validate_judgments(job, data['judgments'], adjudication=(stage == 'adjudication'))
        if problems:
            raise ValueError(f'{stage}/{group}: ' + '; '.join(problems[:5]))
        for judgment in data['judgments']:
            m = mapping[judgment['answer_id']]
            key = (m['arm'], m['pass'], m['question_id'])
            result[key] = {**judgment, 'arm': m['arm'], 'pass': m['pass']}
    return result


def shuffled_pair(key: Key, first, second) -> tuple[dict, dict]:
    """Opinions A and B in a reproducible random order, and which source each label stands for."""
    swap = random.Random(rank('adjudication/order', key_text(key))).random() < 0.5
    pair = (second, first) if swap else (first, second)
    sources = ('secondary', 'primary') if swap else ('primary', 'secondary')
    return {'A': pair[0], 'B': pair[1]}, {'A': sources[0], 'B': sources[1]}
