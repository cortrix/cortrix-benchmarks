"""A reimplementation of the counting and curve logic of CUAD's official evaluate.py.

The upstream evaluate.py has no license and is never copied into this repository; score.py runs the user's own unmodified
copy. This module is a clean reimplementation of the same arithmetic, used for two things:

* per-cell true positive, false positive and false negative counts at any threshold (the official script reports pooled
  numbers only), which the paired statistics in analyze.py need;
* a cross-check: score.py compares these counts, and the AUPR they give, with the official script's own output and stops
  when they disagree.

What is reproduced, step by step (all of it follows the official script):
* a prediction counts at threshold t when its probability is greater than t; the empty text is not a prediction, and a
  repeated text keeps the last probability given for it;
* two spans match when the Jaccard index of their lowercased word sets, after removing . , ; : and turning / into a
  space, is at least 0.5; for a question whose id contains "Parties" a gold span that is a substring of the prediction
  also matches;
* a gold span is a true positive when any prediction matches it, otherwise a false negative; a prediction that matches no
  gold span is a false positive; for a question with no gold span every prediction is a false positive;
* the curve runs over the thresholds 0.99, 0.98, ... 0.01, then 0.001 and 0 (101 values), starting from the point
  (recall 0, precision 1); precision is made non-increasing in recall from the right (process_precisions); the area is
  the trapezoid area; a NaN area is reported as 0.
Requires numpy for the threshold list and the trapezoid sum (the official script needs numpy, pandas and scikit-learn).
"""
from __future__ import annotations

import math

import numpy as np

IOU_THRESH = 0.5
THRESHOLDS = [float(x) for x in np.arange(0.99, 0, -0.01)] + [0.001, 0.0]  # the official order, 101 values
_trapezoid = getattr(np, "trapezoid", None) or np.trapz


def get_jaccard(gt: str, pred: str) -> float:
    for token in (".", ",", ";", ":"):
        gt = gt.replace(token, "")
        pred = pred.replace(token, "")
    gt = gt.lower().replace("/", " ")
    pred = pred.lower().replace("/", " ")
    gt_words, pred_words = set(gt.split(" ")), set(pred.split(" "))
    return len(gt_words & pred_words) / len(gt_words | pred_words)


def is_match(answer: str, pred: str, key: str) -> bool:
    if "Parties" in key and answer in pred:
        return True
    return get_jaccard(answer, pred) >= IOU_THRESH


def cell_counts(answers: list[str], preds: list[str], key: str) -> tuple[int, int, int]:
    """(tp, fp, fn) of one question."""
    if not answers:
        return 0, len(preds), 0
    tp = sum(1 for a in answers if any(is_match(a, p, key) for p in preds))
    fp = sum(1 for p in preds if not any(is_match(a, p, key) for a in answers))
    return tp, fp, len(answers) - tp


def preds_at(nbest_for_question: list[dict], threshold: float) -> list[str]:
    """The texts whose probability is greater than the threshold (one probability per text: the last one given)."""
    probs = {}
    for p in nbest_for_question:
        if p["text"] != "":
            probs[p["text"]] = p["probability"]
    return [t for t, pr in probs.items() if pr > threshold]


def curve_counts(gold: dict[str, list[str]], nbest: dict[str, list[dict]]) -> dict[str, list[tuple[int, int, int]]]:
    """qa_id -> [(tp, fp, fn)] over THRESHOLDS."""
    assert sorted(gold) == sorted(nbest), "gold and predictions cover different questions"
    out = {}
    for k in gold:
        seen, rows = {}, []  # the prediction set changes at few thresholds; counts depend on the set only
        for t in THRESHOLDS:
            preds = tuple(preds_at(nbest[k], t))
            if preds not in seen:
                seen[preds] = cell_counts(gold[k], list(preds), k)
            rows.append(seen[preds])
        out[k] = rows
    return out


def process_precisions(precision: list[float]) -> list[float]:
    """Official: make precision non-increasing in recall, from the right. Python's max() keeps its first argument when the
    second is NaN, and the official script relies on that."""
    best = precision[::-1]
    for i in range(1, len(best)):
        best[i] = max(best[i - 1], best[i])
    return best[::-1]


def curve_points(summed: np.ndarray) -> tuple[list[float], list[float]]:
    """(precisions, recalls) with the leading (1, 0) point, from pooled counts of shape (len(THRESHOLDS), 3)."""
    precisions, recalls = [1.0], [0.0]
    for tp, fp, fn in summed:
        precisions.append(float(tp / (tp + fp)) if tp + fp > 0 else math.nan)
        recalls.append(float(tp / (tp + fn)) if tp + fn > 0 else math.nan)
    return precisions, recalls


def aupr_of(precisions: list[float], recalls: list[float]) -> float:
    processed = process_precisions(list(precisions))
    dx = np.diff(np.array(recalls))
    if np.any(dx < 0):
        raise ValueError("recalls are not monotonic")
    area = float(_trapezoid(processed, recalls))
    return 0.0 if math.isnan(area) else area


def aupr(summed: np.ndarray) -> float:
    return aupr_of(*curve_points(summed))


def prec_at_recall(summed: np.ndarray, recall_thresh: float) -> float:
    """Official get_prec_at_recall, including its pairing: the processed precision list starts with the (1, 0) point and is
    zipped with the recall list and the 101 thresholds, so the pairs are the same as in the official script."""
    precisions, recalls = curve_points(summed)
    processed = process_precisions(list(precisions))
    result = 0.0
    for prec, recall, _ in zip(processed, recalls, THRESHOLDS):
        if recall >= recall_thresh:
            result = float(prec)
            break
    return result


def pooled_at(counts: dict[str, list[tuple[int, int, int]]], index: int) -> tuple[int, int, int]:
    return tuple(sum(v[index][i] for v in counts.values()) for i in range(3))
