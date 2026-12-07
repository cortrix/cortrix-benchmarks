"""Score sessions, or a predictions file, with CUAD's unmodified official evaluate.py, and cross-check with cuad_metrics.py.

The official script has no license, so it is not in this repository. Download it and category_descriptions.csv from the
upstream commit named in common.py (URLs: python3 prepare_data.py --urls), keep them anywhere, and pass their paths. Both
are checked against pinned SHA-256 values and copied byte for byte into the scoring folder; the script is run as
`python evaluate.py` in the layout it expects. The python that runs it needs numpy, pandas and scikit-learn
(--python selects it; the default is the python running this script).

Two modes:
  sessions     python3 score.py sessions --test-json T --evaluate-py E --category-descriptions C --out OUT \\
                   --sessions <work>/sessions/tuned-sonnet [--paired-with <work>/sessions/native-sonnet ...]
               Scores the valid sessions of one arm and model (cells valid in every --paired-with folder too).
               Probabilities are assigned over exactly the sessions scored (postprocess.assign_probabilities).
  predictions  python3 score.py predictions --test-json T --evaluate-py E --category-descriptions C --out OUT \\
                   --predictions nbest_predictions.json [--per-cell published/per-cell/tuned-sonnet.json]
               Scores a predictions file in the official n-best format, for example one from a published bundle.

Output: OUT/official/ (the layout evaluate.py reads), OUT/scores.json. Stops with a non-zero exit when the official
per-cell counts and the reimplementation disagree, or when the AUPR printed by evaluate.py differs from ours.
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common
import cuad_metrics
import postprocess

DRIVER = r'''
import json, sys
import evaluate as ev
gold = ev.get_answers(ev.load_json("./data/test.json"))
pred = ev.load_json("./trained_models/roberta-base/nbest_predictions_.json")
assert sorted(pred) == sorted(gold)
preds = ev.get_preds(pred, 0.5)
cells = {}
for key in gold:
    p, r = ev.compute_precision_recall({key: gold[key]}, {key: preds[key]})
    n_ans, n_pred = len(gold[key]), len(preds[key])
    if n_ans == 0:
        tp, fn, fp = 0, 0, n_pred
    else:
        tp = round(r * n_ans)
        fn = n_ans - tp
        fp = n_pred if tp == 0 else round(tp / p) - tp
    cells[key] = [tp, fp, fn]
P, R = ev.compute_precision_recall(gold, preds)
json.dump({"cells": cells, "precision": None if P != P else P, "recall": None if R != R else R}, sys.stdout)
'''


def official_numbers(stdout: str) -> dict:
    """evaluate.py prints a line like: AUPR: 0.567, Precision at 80% Recall: 0.422, Precision at 90% Recall: 0.000"""
    found = {}
    for key in ("AUPR", "Precision at 80% Recall", "Precision at 90% Recall"):
        m = re.search(re.escape(key) + r"'?\"?:\s*([0-9.]+)", stdout)
        found[key] = float(m.group(1)) if m else None
    return found


def check_upstream_file(path, size: int, sha256: str, name: str) -> Path:
    p = Path(path)
    if not p.is_file():
        raise SystemExit(f"{name} not found at {p}; download it from the pinned upstream commit (prepare_data.py --urls)")
    if p.stat().st_size != size or common.sha256_file(p) != sha256:
        raise SystemExit(f"{name} at {p} does not match the pinned upstream file (size {size}, SHA-256 {sha256})")
    return p


def gold_from_test_json(test_json, qa_ids) -> dict:
    """qa_id -> list of answer dicts, taken from the official test.json. Used only here, never given to a session."""
    wanted = set(qa_ids)
    out = {}
    for d in common.load_json(test_json)["data"]:
        for qa in d["paragraphs"][0]["qas"]:
            if qa["id"] in wanted:
                out[qa["id"]] = qa["answers"]
    missing = wanted - set(out)
    if missing:
        raise SystemExit(f"{len(missing)} question id(s) are not in test.json, e.g. {sorted(missing)[:2]}")
    return out


def gold_json(test_json, qa_ids) -> dict:
    """A test.json-shaped file holding exactly the given questions (contract text and answers as upstream)."""
    wanted = set(qa_ids)
    data = []
    for d in common.load_json(test_json)["data"]:
        qas = [qa for qa in d["paragraphs"][0]["qas"] if qa["id"] in wanted]
        if qas:
            data.append({"title": d["title"], "paragraphs": [{"context": d["paragraphs"][0]["context"], "qas": qas}]})
    return {"version": "subset", "data": data}


def score_predictions(nbest: dict, test_json, evaluate_py, category_descriptions, out_dir, python=None) -> dict:
    out = Path(out_dir)
    root = out / "official"
    if root.exists():
        shutil.rmtree(root)
    (root / "data").mkdir(parents=True)
    (root / "trained_models" / "roberta-base").mkdir(parents=True)
    ev = check_upstream_file(evaluate_py, common.EVALUATE_PY_BYTES, common.EVALUATE_PY_SHA256, "evaluate.py")
    desc = check_upstream_file(category_descriptions, common.CATEGORY_DESCRIPTIONS_BYTES, common.CATEGORY_DESCRIPTIONS_SHA256,
                               "category_descriptions.csv")
    shutil.copyfile(ev, root / "evaluate.py")
    shutil.copyfile(desc, root / "category_descriptions.csv")
    gold = gold_from_test_json(test_json, nbest)
    common.save_json(root / "data" / "test.json", gold_json(test_json, nbest))
    common.save_json(root / "trained_models" / "roberta-base" / "nbest_predictions_.json", nbest)
    py = python or sys.executable
    main_run = subprocess.run([py, "evaluate.py"], cwd=root, capture_output=True, text=True, timeout=1800)
    official_main = {"returncode": main_run.returncode, "stdout": main_run.stdout.strip(), "stderr": main_run.stderr[-600:]}
    drv = subprocess.run([py, "-c", DRIVER], cwd=root, capture_output=True, text=True, timeout=1800)
    if drv.returncode != 0:
        raise SystemExit("evaluate.py could not be imported or run:\n" + drv.stderr[-800:])
    official = json.loads(drv.stdout)

    answers = {k: [a["text"] for a in v] for k, v in gold.items()}
    ours = {k: list(cuad_metrics.cell_counts(answers[k], cuad_metrics.preds_at(nbest[k], 0.5), k)) for k in answers}
    disagree = {k: {"official": official["cells"][k], "ours": ours[k]} for k in ours if official["cells"][k] != ours[k]}
    tp, fp, fn = (sum(v[i] for v in ours.values()) for i in range(3))
    prec, rec = (tp / (tp + fp) if tp + fp else None), (tp / (tp + fn) if tp + fn else None)
    pooled_ok = official["precision"] == prec and official["recall"] == rec

    counts = cuad_metrics.curve_counts(answers, nbest)
    keys = sorted(counts)
    import numpy as np
    table = np.array([counts[k] for k in keys], dtype=float).sum(0)
    our_curve = {"AUPR": round(cuad_metrics.aupr(table), 3), "Precision at 80% Recall": round(cuad_metrics.prec_at_recall(table, 0.8), 3),
                 "Precision at 90% Recall": round(cuad_metrics.prec_at_recall(table, 0.9), 3)}
    official_curve = official_numbers(official_main["stdout"])
    curve_ok = official_curve == our_curve
    result = {"cells": len(keys), "threshold": 0.5, "ours": {"tp": tp, "fp": fp, "fn": fn, "precision": prec, "recall": rec},
              "official": {"precision": official["precision"], "recall": official["recall"], "main_run": official_main,
                           **{"numbers": official_curve}},
              "ours_curve": our_curve,
              "per_cell": {k: {"official_tp_fp_fn": official["cells"][k], "ours_tp_fp_fn": ours[k]} for k in ours},
              "agree": not disagree and pooled_ok and curve_ok and official_main["returncode"] == 0, "disagreements": disagree}
    common.save_json(out / "scores.json", result)
    if not result["agree"]:
        raise SystemExit("evaluate.py and the reimplementation DISAGREE: " + json.dumps(
            {k: result[k] for k in ("disagreements", "ours_curve")} | {"official": official_curve, "pooled_ok": pooled_ok})[:1500])
    result["_counts"] = counts
    return result


def collect_sessions(session_dir, paired_with) -> list[Path]:
    def valid(d: Path) -> bool:
        m = d / "metrics.json"
        return m.exists() and common.load_json(m)["valid"] and (d / "postprocess.json").exists()
    folders = sorted(p for p in Path(session_dir).iterdir() if p.is_dir() and valid(p))
    for other in paired_with:
        ok = {p.name for p in Path(other).iterdir() if p.is_dir() and valid(p)}
        folders = [f for f in folders if f.name in ok]
    return folders


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("mode", choices=["sessions", "predictions"])
    ap.add_argument("--test-json", required=True)
    ap.add_argument("--evaluate-py", required=True)
    ap.add_argument("--category-descriptions", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--python", help="python with numpy, pandas and scikit-learn for evaluate.py (default: this python)")
    ap.add_argument("--sessions")
    ap.add_argument("--paired-with", action="append", default=[])
    ap.add_argument("--predictions")
    ap.add_argument("--per-cell", help="a published per-cell file; its curve counts must equal the ones recomputed here")
    a = ap.parse_args(argv)
    if a.mode == "sessions":
        if not a.sessions:
            raise SystemExit("--sessions is required")
        folders = collect_sessions(a.sessions, a.paired_with)
        if not folders:
            raise SystemExit("no valid post-processed sessions found")
        postprocess.assign_probabilities(folders)
        nbest = {}
        for f in folders:
            pp, cell = common.load_json(f / "postprocess.json"), common.load_json(f / "cell.json")
            assert cell["qa_id"] not in nbest, f"duplicate cell {cell['qa_id']} (score one run per cell)"
            nbest[cell["qa_id"]] = pp["nbest"]
    else:
        if not a.predictions:
            raise SystemExit("--predictions is required")
        nbest = common.load_json(a.predictions)
    result = score_predictions(nbest, a.test_json, a.evaluate_py, a.category_descriptions, a.out, a.python)
    counts = result.pop("_counts")
    if a.per_cell:
        published = {c["qa_id"]: c for c in common.load_json(a.per_cell)["cells"]}
        from analyze import expand_curve
        bad = [k for k in counts if k not in published or [list(x) for x in counts[k]] != expand_curve(published[k]["curve"])]
        if bad:
            raise SystemExit(f"{len(bad)} cell(s) differ from {a.per_cell}, e.g. {bad[:2]}")
        print(f"curve counts of all {len(counts)} cells equal {a.per_cell}")
    print(json.dumps({"cells": result["cells"], "ours": result["ours"], "official_numbers": result["official"]["numbers"], "agree": result["agree"]}, indent=1))


if __name__ == "__main__":
    main()
